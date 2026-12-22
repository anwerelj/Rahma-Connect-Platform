"""
Besoins des associations (BF4) : déclaration, modification, dons réservés pour les couvrir.

Cycle de vie :
    ACTIF ──(quantité reçue suffisante, ou décision de l'association)──> SATISFAIT
    ACTIF ──(association)──> ANNULE
    SATISFAIT / ANNULE ──(association)──> ACTIF

Un don est toujours réservé en entier : s'il dépasse le besoin, le surplus entre dans
le stock de l'association comme n'importe quel don reçu.
"""

from django.db import transaction
from django.db.models import Case, F, Q, Sum, Value, When
from django.db.models.functions import Coalesce, Greatest
from django.urls import reverse
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from ..models import Besoin, Don, Reservation, Utilisateur
from ._commun import _exiger_role, _verrouiller
from .demandes import ORDRE_PRIORITE
from .errors import ActionRefusee, PermissionRefusee
from .matching import classer_dons
from .tracking import notifier

R = Utilisateur.Role
B = Besoin.Statut

CHAMPS_BESOIN_MODIFIABLES = ("categorie", "description", "quantite", "priorite", "localisation")

TRANSITIONS_BESOIN = {
    (B.ACTIF, B.SATISFAIT), (B.ACTIF, B.ANNULE),
    (B.SATISFAIT, B.ACTIF), (B.ANNULE, B.ACTIF),
}


# ---------------------------------------------------------------------------
# Lecture
# ---------------------------------------------------------------------------

def besoins_visibles(user):
    """
    Besoins de l'association (administrateur : tous), actifs et prioritaires d'abord,
    avec leur couverture :
    - quantite_reservee : dons réservés pour ce besoin (en attente, confirmés ou reçus) ;
    - quantite_recue    : part déjà reçue par l'association ;
    - quantite_restante : ce qu'il reste à trouver.
    """
    qs = Besoin.objects.select_related("categorie", "association")
    if not user.is_admin:
        qs = qs.filter(association=user) if user.role == R.ASSOCIATION else qs.none()
    return _avec_couverture(qs).annotate(actif_d_abord=Case(When(statut=B.ACTIF, then=0), default=1)).order_by(
        "actif_d_abord", ORDRE_PRIORITE, "-date_creation", "-pk")


def _avec_couverture(qs):
    return qs.annotate(
        quantite_reservee=Coalesce(
            Sum("reservations__quantite", filter=Q(reservations__statut__in=Reservation.ACTIVES)), 0),
        quantite_recue=Coalesce(
            Sum("reservations__quantite", filter=Q(
                reservations__statut=Reservation.Statut.CONFIRMEE,
                reservations__don__statut__in=(Don.Statut.RECU, Don.Statut.DISTRIBUE),
            )), 0),
    ).annotate(quantite_restante=Greatest(Value(0), F("quantite") - F("quantite_reservee")))


def _couverture(besoin):
    """Le même besoin, relu avec ses quantités réservée / reçue / restante."""
    return _avec_couverture(Besoin.objects).get(pk=besoin.pk)


def dons_pour_besoin(besoin):
    """Dons disponibles de la catégorie du besoin, du meilleur score au moins bon (§8.2)."""
    from .donations import dons_disponibles  # import local : évite un import circulaire

    dons = dons_disponibles().filter(categorie=besoin.categorie).select_related("categorie", "donateur")
    restante = _couverture(besoin).quantite_restante
    return classer_dons(dons, besoin, besoin.association, _("l'association"), quantite=restante)


# ---------------------------------------------------------------------------
# Actions de l'association
# ---------------------------------------------------------------------------

def creer_besoin(association, *, categorie, description, quantite, priorite, localisation, demande=None):
    _exiger_role(association, R.ASSOCIATION)
    return Besoin.objects.create(
        association=association, categorie=categorie, description=description,
        quantite=quantite, priorite=priorite, localisation=localisation, demande=demande,
    )


def _besoin_de(besoin_id, acteur):
    _exiger_role(acteur, R.ASSOCIATION)
    besoin = _verrouiller(Besoin, besoin_id)
    if not acteur.is_admin and besoin.association_id != acteur.id:
        raise PermissionRefusee(_("Ce besoin appartient à une autre association."))
    return besoin


@transaction.atomic
def modifier_besoin(besoin_id, acteur, **champs):
    besoin = _besoin_de(besoin_id, acteur)
    if besoin.statut != B.ACTIF:
        raise ActionRefusee(_("Seul un besoin actif peut être modifié. Rouvrez-le d'abord."))
    inconnus = set(champs) - set(CHAMPS_BESOIN_MODIFIABLES)
    if inconnus:
        raise ActionRefusee(f"Champ(s) non modifiable(s) : {', '.join(sorted(inconnus))}")
    categorie = champs.get("categorie", besoin.categorie)
    if categorie != besoin.categorie and besoin.reservations.filter(statut__in=Reservation.ACTIVES).exists():
        raise ActionRefusee(_("La catégorie ne peut plus changer : un don est déjà réservé pour ce besoin."))
    for nom, valeur in champs.items():
        setattr(besoin, nom, valeur)
    besoin.save(update_fields=list(champs))
    _satisfaire_si_couvert(besoin)
    return besoin


@transaction.atomic
def changer_statut_besoin(besoin_id, code, acteur):
    """Marquer satisfait, annuler ou rouvrir un besoin."""
    besoin = _besoin_de(besoin_id, acteur)
    if (besoin.statut, code) not in TRANSITIONS_BESOIN:
        raise ActionRefusee()
    besoin.statut = code
    besoin.save(update_fields=["statut"])
    return besoin


# ---------------------------------------------------------------------------
# Appelé par les réservations / missions / dons
# ---------------------------------------------------------------------------

def verifier_besoin_pour_reservation(besoin, don, association):
    """Contrôles avant de réserver un don pour un besoin (appelé par reserver_don)."""
    if besoin.association_id != association.id:
        raise PermissionRefusee(_("Ce besoin appartient à une autre association."))
    if besoin.statut != B.ACTIF:
        raise ActionRefusee(_("Ce besoin n'est plus actif."))
    if don.categorie_id != besoin.categorie_id:
        raise ActionRefusee(_("Ce don n'est pas de la catégorie du besoin."))
    if _couverture(besoin).quantite_restante == 0:
        raise ActionRefusee(_("Les dons déjà réservés couvrent ce besoin."))


def _satisfaire_si_couvert(besoin):
    if besoin.statut != B.ACTIF or _couverture(besoin).quantite_recue < besoin.quantite:
        return False
    besoin.statut = B.SATISFAIT
    besoin.save(update_fields=["statut"])
    return True


def actualiser_besoin_du_don(don):
    """Don reçu : le besoin qu'il couvre passe à « Satisfait » si la quantité reçue suffit."""
    besoin_id = (
        Reservation.objects.filter(don=don, statut=Reservation.Statut.CONFIRMEE, besoin__isnull=False)
        .values_list("besoin_id", flat=True).first()
    )
    if besoin_id is None:
        return
    besoin = _verrouiller(Besoin, besoin_id)
    if _satisfaire_si_couvert(besoin):
        notifier(
            besoin.association, gettext_lazy("Besoin satisfait"),
            gettext_lazy("Les dons reçus couvrent votre besoin « %(besoin)s » (%(quantite)s unité(s))."),
            reverse("asso_besoin_detail", args=[besoin.pk]),
            besoin=besoin.description, quantite=besoin.quantite,
        )
