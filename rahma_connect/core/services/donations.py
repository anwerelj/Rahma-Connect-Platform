"""
Dons (BF2) et demandes d'aide (BF3) : création et cycle de vie.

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

from ..models import DemandeAide, Don, Utilisateur
from .errors import ActionRefusee, Introuvable, PermissionRefusee
from .photos import preparer_photo
from .tracking import changer_statut, enregistrer_historique, notifier

R = Utilisateur.Role


def _verrouiller(modele, pk):
    try:
        return modele.objects.select_for_update().get(pk=pk)
    except modele.DoesNotExist:
        raise Introuvable()


def _exiger_role(acteur, *roles):
    if not acteur.has_role(*roles):
        raise PermissionRefusee()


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
        raise ActionRefusee("La date limite ne peut pas être dans le passé.")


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
        raise PermissionRefusee("Ce don ne vous appartient pas.")
    if don.statut != Don.Statut.DISPONIBLE:
        raise ActionRefusee("Un don réservé, collecté ou annulé ne peut plus être modifié.")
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
def changer_statut_don(don_id, code, acteur):
    don = _verrouiller(Don, don_id)
    role_attendu = TRANSITIONS_DON.get((don.statut, code))
    if role_attendu is None:
        raise ActionRefusee()
    _exiger_role(acteur, role_attendu)
    if role_attendu == R.DONATEUR and not acteur.is_admin and don.donateur_id != acteur.id:
        raise PermissionRefusee("Ce don ne vous appartient pas.")
    return changer_statut(don, code, acteur)


# ---------------------------------------------------------------------------
# Demandes d'aide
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
        statut=DemandeAide.Statut.EN_ATTENTE,
    )
    enregistrer_historique(demande, DemandeAide.Statut.CREE, demande.statut, beneficiaire, "Demande soumise")
    return demande


@transaction.atomic
def traiter_demande(demande_id, code, acteur, motif_refus=""):
    """Validation ou refus d'une demande par une association."""
    if code not in (DemandeAide.Statut.VALIDE, DemandeAide.Statut.REFUSE):
        raise ActionRefusee()
    _exiger_role(acteur, R.ASSOCIATION)
    demande = _verrouiller(DemandeAide, demande_id)
    if demande.statut != DemandeAide.Statut.EN_ATTENTE:
        raise ActionRefusee("Cette demande a déjà été traitée.")
    demande.association = acteur if acteur.role == R.ASSOCIATION else None
    demande.date_traitement = timezone.now()
    demande.motif_refus = motif_refus if code == DemandeAide.Statut.REFUSE else ""
    changer_statut(demande, code, acteur, motif_refus,
                   champs=("association", "date_traitement", "motif_refus"))
    if code == DemandeAide.Statut.VALIDE:
        notifier(demande.beneficiaire, "Demande validée",
                 f"Votre demande « {demande.titre} » a été validée par une association.",
                 reverse("demande_detail", args=[demande.pk]))
    else:
        notifier(demande.beneficiaire, "Demande refusée",
                 f"Votre demande « {demande.titre} » a été refusée. {motif_refus}".strip(),
                 reverse("demande_detail", args=[demande.pk]))
    return demande


@transaction.atomic
def confirmer_reception_demande(demande_id, acteur):
    """Le bénéficiaire confirme avoir reçu l'aide."""
    _exiger_role(acteur, R.BENEFICIAIRE)
    demande = _verrouiller(DemandeAide, demande_id)
    if demande.statut != DemandeAide.Statut.EN_LIVRAISON:
        raise ActionRefusee()
    if not acteur.is_admin and demande.beneficiaire_id != acteur.id:
        raise PermissionRefusee("Cette demande ne vous appartient pas.")
    return changer_statut(demande, DemandeAide.Statut.RECU, acteur)
