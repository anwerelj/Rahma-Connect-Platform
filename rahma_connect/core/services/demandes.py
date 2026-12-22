"""
Demandes d'aide (BF3) : soumission, validation, suivi jusqu'à la réception.

Cycle de vie :
    EN_ATTENTE ──(association vérifiée)──> VALIDE ou REFUSE (avec motif)
    EN_ATTENTE ──(bénéficiaire)──> ANNULEE
    VALIDE ──(le donateur accepte la réservation d'un don lié)──> DON_TROUVE
    DON_TROUVE ──(livraison démarrée ou don distribué)──> EN_LIVRAISON
    EN_LIVRAISON ──(bénéficiaire)──> RECU

Les passages DON_TROUVE et EN_LIVRAISON sont déclenchés automatiquement par
services.reservations et services.donations via `avancer_demande_liee`.
"""

from django.db import transaction
from django.db.models import Case, IntegerField, Q, Value, When
from django.urls import reverse
from django.utils import timezone

from ..models import DemandeAide, Priorite, Reservation, Utilisateur
from ._commun import _exiger_association_verifiee, _exiger_role, _verrouiller, association_verifiee
from .errors import ActionRefusee, PermissionRefusee
from .geo import distance_entre
from .matching import evaluer_don
from .tracking import changer_statut, enregistrer_historique, notifier

R = Utilisateur.Role
S = DemandeAide.Statut

ORDRE_PRIORITE = Case(
    When(priorite=Priorite.URGENTE, then=Value(0)),
    When(priorite=Priorite.ELEVEE, then=Value(1)),
    When(priorite=Priorite.MOYENNE, then=Value(2)),
    default=Value(3),
    output_field=IntegerField(),
)

CHAMPS_DEMANDE_MODIFIABLES = (
    "titre", "categorie", "description", "quantite", "motif",
    "priorite", "localisation", "latitude", "longitude",
)


def _lien(demande):
    return reverse("demande_detail", args=[demande.pk])


# ---------------------------------------------------------------------------
# Lecture
# ---------------------------------------------------------------------------

def demandes_visibles(user):
    """Demandes qu'un utilisateur peut consulter.

    - bénéficiaire : uniquement les siennes ;
    - association vérifiée : les demandes en attente + celles qu'elle a traitées ;
    - administrateur : toutes.
    """
    qs = DemandeAide.objects.all()
    if user.is_admin:
        return qs
    if user.role == R.BENEFICIAIRE:
        return qs.filter(beneficiaire=user)
    if user.role == R.ASSOCIATION and association_verifiee(user):
        return qs.filter(Q(statut=S.EN_ATTENTE) | Q(association=user))
    return qs.none()


def demandes_en_attente():
    """Demandes à examiner, les plus urgentes puis les plus anciennes d'abord."""
    return (
        DemandeAide.objects.filter(statut=S.EN_ATTENTE)
        .annotate(ordre_priorite=ORDRE_PRIORITE)
        .order_by("ordre_priorite", "date_creation", "pk")
    )


def dons_compatibles(demande):
    """
    Dons disponibles de la même catégorie, du meilleur score au moins bon (§8.2).

    Chaque don reçoit `score` (sur 100), `criteres` (détail du score) et `distance_km`,
    mesurée depuis l'association qui suit la demande ; tant qu'il n'y en a pas (ou si
    elle n'a pas de position), depuis le lieu de la demande.
    """
    from .donations import dons_disponibles  # import local : évite un import circulaire

    dons = list(dons_disponibles().filter(categorie=demande.categorie).select_related("categorie", "donateur"))
    association = demande.association
    if association is not None and association.latitude is not None and association.longitude is not None:
        origine, repere = association, "l'association"
    else:
        origine, repere = demande, "la demande"
    for don in dons:
        don.distance_km = distance_entre(origine, don)
        don.score, don.criteres = evaluer_don(demande, don, don.distance_km, repere)
    dons.sort(key=lambda d: (-d.score, d.distance_km is None, d.distance_km or 0, -d.pk))
    return dons


def demande_liee_au_don(don):
    """Demande couverte par la réservation active de ce don (ou None)."""
    reservation = (
        Reservation.objects.filter(don=don, statut__in=Reservation.ACTIVES, demande__isnull=False)
        .select_related("demande").first()
    )
    return reservation.demande if reservation else None


# ---------------------------------------------------------------------------
# Bénéficiaire
# ---------------------------------------------------------------------------

@transaction.atomic
def soumettre_demande(beneficiaire, *, titre, categorie, description, quantite, motif,
                      priorite, localisation, latitude=None, longitude=None):
    _exiger_role(beneficiaire, R.BENEFICIAIRE)
    demande = DemandeAide.objects.create(
        beneficiaire=beneficiaire, titre=titre, categorie=categorie, description=description,
        quantite=quantite, motif=motif, priorite=priorite, localisation=localisation,
        latitude=latitude if latitude is not None else beneficiaire.latitude,
        longitude=longitude if longitude is not None else beneficiaire.longitude,
        statut=S.EN_ATTENTE,
    )
    enregistrer_historique(demande, S.CREE, demande.statut, beneficiaire, "Demande soumise")
    notifier(beneficiaire, "Demande envoyée",
             f"Votre demande « {demande.titre} » a été envoyée et attend l'examen d'une association.",
             _lien(demande))

    associations = Utilisateur.objects.filter(
        role=R.ASSOCIATION,
        is_active=True,
        profil_association__statut_verification="VERIFIEE",
    ).distinct()
    compatible = dons_compatibles(demande)
    titres = ", ".join(don.titre for don in compatible[:3])
    for association in associations:
        if titres:
            message = (
                f"Nouvelle demande {demande.priorite.lower()} : « {demande.titre} » "
                f"({demande.quantite} unité(s)). Dons recommandés : {titres}."
            )
        else:
            message = (
                f"Nouvelle demande {demande.priorite.lower()} : « {demande.titre} » "
                f"({demande.quantite} unité(s))."
            )
        notifier(association, "Nouvelle demande à examiner", message, _lien(demande))

    if priorite == Priorite.URGENTE:
        for admin in Utilisateur.objects.filter(role=R.ADMIN, is_active=True):
            notifier(
                admin,
                "Demande urgente sans réponse",
                f"La demande urgente « {demande.titre} » attend une prise en charge.",
                _lien(demande),
            )
    return demande


def _demande_du_beneficiaire(demande_id, acteur):
    _exiger_role(acteur, R.BENEFICIAIRE)
    demande = _verrouiller(DemandeAide, demande_id)
    if not acteur.is_admin and demande.beneficiaire_id != acteur.id:
        raise PermissionRefusee("Cette demande ne vous appartient pas.")
    return demande


@transaction.atomic
def modifier_demande(demande_id, acteur, **champs):
    """Le bénéficiaire modifie sa demande tant qu'elle n'a pas été examinée."""
    demande = _demande_du_beneficiaire(demande_id, acteur)
    if demande.statut != S.EN_ATTENTE:
        raise ActionRefusee("Une demande déjà examinée ne peut plus être modifiée.")
    inconnus = set(champs) - set(CHAMPS_DEMANDE_MODIFIABLES)
    if inconnus:
        raise ActionRefusee(f"Champ(s) non modifiable(s) : {', '.join(sorted(inconnus))}")
    for nom, valeur in champs.items():
        setattr(demande, nom, valeur)
    demande.save()
    enregistrer_historique(demande, demande.statut, demande.statut, acteur, "Demande modifiée")
    return demande


@transaction.atomic
def annuler_demande(demande_id, acteur):
    """Le bénéficiaire retire sa demande tant qu'elle n'a pas été examinée."""
    demande = _demande_du_beneficiaire(demande_id, acteur)
    if demande.statut != S.EN_ATTENTE:
        raise ActionRefusee("Seule une demande en attente de validation peut être annulée.")
    return changer_statut(demande, S.ANNULEE, acteur, "Annulée par le bénéficiaire")


@transaction.atomic
def confirmer_reception_demande(demande_id, acteur):
    """Le bénéficiaire confirme avoir reçu l'aide."""
    demande = _demande_du_beneficiaire(demande_id, acteur)
    if demande.statut != S.EN_LIVRAISON:
        raise ActionRefusee("La réception ne peut être confirmée qu'une fois la livraison en cours.")
    changer_statut(demande, S.RECU, acteur)
    if demande.association_id:
        notifier(demande.association, "Aide reçue",
                 f"{demande.beneficiaire.nom} a confirmé la réception pour « {demande.titre} ».",
                 _lien(demande))
    return demande


# ---------------------------------------------------------------------------
# Association
# ---------------------------------------------------------------------------

@transaction.atomic
def traiter_demande(demande_id, code, acteur, motif_refus=""):
    """Validation ou refus (avec motif obligatoire) par une association vérifiée."""
    if code not in (S.VALIDE, S.REFUSE):
        raise ActionRefusee()
    _exiger_association_verifiee(acteur, "examiner des demandes")
    motif_refus = (motif_refus or "").strip()
    if code == S.REFUSE and not motif_refus:
        raise ActionRefusee("Indiquez le motif du refus : il sera communiqué au bénéficiaire.")
    demande = _verrouiller(DemandeAide, demande_id)
    if demande.statut != S.EN_ATTENTE:
        raise ActionRefusee("Cette demande a déjà été traitée.")

    demande.association = acteur if acteur.role == R.ASSOCIATION else None
    demande.date_traitement = timezone.now()
    demande.motif_refus = motif_refus[:200] if code == S.REFUSE else ""
    changer_statut(demande, code, acteur, demande.motif_refus,
                   champs=("association", "date_traitement", "motif_refus"))
    if code == S.VALIDE:
        notifier(demande.beneficiaire, "Demande validée",
                 f"Votre demande « {demande.titre} » a été validée par {acteur.nom}. "
                 f"L'association recherche maintenant un don.",
                 _lien(demande), email=True)
    else:
        notifier(demande.beneficiaire, "Demande refusée",
                 f"Votre demande « {demande.titre} » a été refusée. Motif : {demande.motif_refus}",
                 _lien(demande), email=True)
    return demande


def verifier_demande_pour_reservation(demande, association):
    """Contrôles avant de réserver un don pour une demande (appelé par reserver_don)."""
    if demande.statut != S.VALIDE:
        raise ActionRefusee("Un don ne peut être réservé que pour une demande validée et sans don trouvé.")
    if not association.is_admin and demande.association_id != association.id:
        raise PermissionRefusee("Cette demande est suivie par une autre association.")
    if Reservation.objects.filter(demande=demande, statut__in=Reservation.ACTIVES).exists():
        raise ActionRefusee("Un don est déjà réservé pour cette demande (en attente de réponse du donateur).")


# ---------------------------------------------------------------------------
# Avancement automatique (appelé par les réservations / missions / dons)
# ---------------------------------------------------------------------------

_MESSAGES = {
    S.DON_TROUVE: ("Un don a été trouvé",
                   "Un don correspondant à votre demande « {titre} » a été trouvé. "
                   "L'association organise maintenant la remise."),
    S.EN_LIVRAISON: ("Livraison en cours",
                     "L'aide pour votre demande « {titre} » est en route. "
                     "Pensez à confirmer la réception dans l'application."),
}

_DEPUIS = {S.DON_TROUVE: (S.VALIDE,), S.EN_LIVRAISON: (S.VALIDE, S.DON_TROUVE)}


def avancer_demande_liee(demande_id, nouveau, acteur, commentaire=""):
    """Fait avancer une demande liée à un don, si elle est à l'étape précédente.

    Ne lève jamais d'erreur : l'action principale (sur le don, la mission...)
    ne doit pas échouer à cause de la demande.
    """
    if demande_id is None:
        return None
    demande = DemandeAide.objects.select_for_update().filter(pk=demande_id).first()
    if demande is None or demande.statut not in _DEPUIS[nouveau]:
        return None
    changer_statut(demande, nouveau, acteur, commentaire)
    titre, message = _MESSAGES[nouveau]
    notifier(demande.beneficiaire, titre, message.format(titre=demande.titre), _lien(demande), email=True)
    return demande
