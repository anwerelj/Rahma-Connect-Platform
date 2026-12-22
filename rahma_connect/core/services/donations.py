"""
Dons (BF2) : publication, modification et cycle de vie.
(Les demandes d'aide — BF3 — sont dans services/demandes.py.)

Toutes les fonctions qui modifient un statut :
- verrouillent la ligne (select_for_update) dans une transaction ;
- vérifient la transition et le rôle de l'acteur ;
- tracent le changement (HistoriqueStatut) ;
- lèvent ActionRefusee / PermissionRefusee si l'action est interdite.
"""

from django.db import transaction
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from ..data import traduire_nom_lazy
from ..models import Don, Utilisateur
from ._commun import _exiger_role, _verrouiller  # noqa: F401 (réexportés pour reservations)
from .demandes import avancer_demande_liee, demande_liee_au_don
from .errors import ActionRefusee, PermissionRefusee
from .photos import preparer_photo
from .tracking import changer_statut, enregistrer_historique, notifier

R = Utilisateur.Role


# ---------------------------------------------------------------------------
# Dons
# ---------------------------------------------------------------------------

def dons_disponibles():
    """Dons proposés aux associations : disponibles et non expirés."""
    return Don.objects.filter(statut=Don.Statut.DISPONIBLE).filter(
        Q(date_limite__isnull=True) | Q(date_limite__gte=timezone.localdate())
    )


def dons_visibles(user):
    """Dons qu'un utilisateur peut consulter en détail.

    Un donateur ne voit que ses propres dons ; associations, partenaires
    logistiques et administrateurs voient tous les dons.
    """
    if user.is_admin or user.role in (R.ASSOCIATION, R.LOGISTIQUE):
        return Don.objects.all()
    if user.role == R.DONATEUR:
        return Don.objects.filter(donateur=user)
    return Don.objects.none()


def _verifier_date_limite(date_limite):
    if date_limite and date_limite < timezone.localdate():
        raise ActionRefusee(_("La date limite ne peut pas être dans le passé."))


@transaction.atomic
def publier_don(donateur, *, titre, categorie, description, quantite, etat, localisation,
                date_limite=None, latitude=None, longitude=None, photo=None):
    _exiger_role(donateur, R.DONATEUR)
    _verifier_date_limite(date_limite)
    don = Don(
        donateur=donateur, titre=titre, categorie=categorie, description=description,
        quantite=quantite, etat=etat, localisation=localisation, date_limite=date_limite,
        latitude=latitude if latitude is not None else donateur.latitude,
        longitude=longitude if longitude is not None else donateur.longitude,
    )
    if photo:
        don.photo = preparer_photo(photo)
    don.save()
    enregistrer_historique(don, "", don.statut, donateur, "Publication du don")
    associations = Utilisateur.objects.filter(
        role=R.ASSOCIATION,
        is_active=True,
        profil_association__statut_verification="VERIFIEE",
    ).distinct()
    for association in associations:
        notifier(
            association,
            gettext_lazy("Nouveau don disponible : %(don)s"),
            gettext_lazy("%(nom)s vient de publier « %(don)s » "
                         "(%(quantite)s unité(s) · %(categorie)s · %(lieu)s)."),
            reverse("don_detail", args=[don.pk]),
            nom=donateur.nom, don=don.titre, quantite=don.quantite,
            categorie=traduire_nom_lazy(don.categorie.nom), lieu=don.localisation,
        )
    return don


CHAMPS_DON_MODIFIABLES = (
    "titre", "categorie", "description", "quantite", "etat",
    "localisation", "date_limite", "latitude", "longitude",
)


@transaction.atomic
def modifier_don(don_id, acteur, *, photo=None, supprimer_photo=False, **champs):
    """Le donateur modifie son don tant qu'il est encore disponible (non réservé)."""
    _exiger_role(acteur, R.DONATEUR)
    don = _verrouiller(Don, don_id)
    if not acteur.is_admin and don.donateur_id != acteur.id:
        raise PermissionRefusee(_("Ce don ne vous appartient pas."))
    if don.statut != Don.Statut.DISPONIBLE:
        raise ActionRefusee(_("Un don réservé, collecté ou annulé ne peut plus être modifié."))
    inconnus = set(champs) - set(CHAMPS_DON_MODIFIABLES)
    if inconnus:
        raise ActionRefusee(f"Champ(s) non modifiable(s) : {', '.join(sorted(inconnus))}")
    if "date_limite" in champs:
        _verifier_date_limite(champs["date_limite"])

    for nom, valeur in champs.items():
        setattr(don, nom, valeur)
    ancienne_photo = don.photo.name if don.photo else ""
    if photo:
        don.photo = preparer_photo(photo)
    elif supprimer_photo:
        don.photo = None
    don.save()
    if ancienne_photo and (photo or supprimer_photo):
        # Supprime l'ancien fichier une fois la transaction validée.
        stockage = Don._meta.get_field("photo").storage
        transaction.on_commit(lambda: stockage.delete(ancienne_photo))
    enregistrer_historique(don, don.statut, don.statut, acteur, "Don modifié")
    return don


# Transitions de don déclenchées directement par un acteur.
# (La réservation passe par services.reservations, la collecte par mission
# peut aussi passer par services.missions.)
TRANSITIONS_DON = {
    ("RESERVE", "COLLECTE"): R.DONATEUR,      # le donateur confirme la remise
    ("COLLECTE", "RECU"): R.ASSOCIATION,      # l'association confirme la réception
    ("RECU", "DISTRIBUE"): R.ASSOCIATION,     # l'association distribue
    ("DISPONIBLE", "ANNULE"): R.DONATEUR,     # le donateur annule
}


@transaction.atomic
def changer_statut_don(don_id, code, acteur, commentaire=""):
    don = _verrouiller(Don, don_id)
    role_attendu = TRANSITIONS_DON.get((don.statut, code))
    if role_attendu is None:
        raise ActionRefusee()
    _exiger_role(acteur, role_attendu)
    if role_attendu == R.DONATEUR and not acteur.is_admin and don.donateur_id != acteur.id:
        raise PermissionRefusee(_("Ce don ne vous appartient pas."))
    changer_statut(don, code, acteur, commentaire)
    from ..models import MouvementStock, Reservation
    from .associations import synchroniser_stock_don
    from .besoins import actualiser_besoin_du_don

    res = (
        Reservation.objects.filter(don=don, statut=Reservation.Statut.CONFIRMEE)
        .select_related("association").first()
    )
    association = res.association if res else (acteur if acteur.role == R.ASSOCIATION else None)
    don_lien = reverse("don_detail", args=[don.pk])

    if code == Don.Statut.COLLECTE and association is not None:
        notifier(
            association,
            gettext_lazy("Don remis : %(don)s"),
            gettext_lazy("Le donateur %(nom)s a confirmé la remise du don « %(don)s » (%(ref)s)."),
            don_lien,
            nom=don.donateur.nom, don=don.titre, ref=don.ref,
        )
    elif code == Don.Statut.RECU:
        synchroniser_stock_don(don, MouvementStock.Type.ENTREE, association, acteur)
        actualiser_besoin_du_don(don)
        notifier(
            don.donateur,
            gettext_lazy("Don reçu : %(don)s"),
            gettext_lazy("L'association a confirmé la réception de votre don « %(don)s » (%(ref)s)."),
            don_lien,
            don=don.titre, ref=don.ref,
        )
    elif code == Don.Statut.DISTRIBUE:
        synchroniser_stock_don(don, MouvementStock.Type.SORTIE, association, acteur)
        notifier(
            don.donateur,
            gettext_lazy("Don distribué : %(don)s"),
            gettext_lazy("Votre don « %(don)s » (%(quantite)s unité(s), %(ref)s) a été distribué aux bénéficiaires."),
            don_lien,
            don=don.titre, quantite=don.quantite, ref=don.ref,
        )
    if code == Don.Statut.DISTRIBUE:
        # Remise directe au bénéficiaire : la demande liée passe en livraison.
        demande = demande_liee_au_don(don)
        if demande is not None:
            avancer_demande_liee(demande.pk, demande.Statut.EN_LIVRAISON, acteur, f"Don {don.ref} distribué")
    return don
