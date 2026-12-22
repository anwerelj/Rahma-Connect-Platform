"""Services d'administration et de modération (BF8)."""

from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils.translation import gettext as _

from ..models import Categorie, Signalement, Utilisateur
from ._commun import _exiger_role, _verrouiller
from .errors import ActionRefusee
from .tracking import notifier


@transaction.atomic
def basculer_statut_utilisateur(user_id, acteur):
    """Bloque ou débloque un compte utilisateur."""
    _exiger_role(acteur, Utilisateur.Role.ADMIN)
    cible = _verrouiller(Utilisateur, user_id)
    if cible.pk == acteur.id:
        raise ActionRefusee(_("Vous ne pouvez pas bloquer votre propre compte."))
    if cible.is_admin:
        raise ActionRefusee(_("Impossible de bloquer un compte administrateur."))
    cible.is_active = not cible.is_active
    cible.save(update_fields=["is_active"])
    return cible


@transaction.atomic
def creer_categorie(acteur, *, nom, description=""):
    """Ajoute une nouvelle catégorie de ressources."""
    _exiger_role(acteur, Utilisateur.Role.ADMIN)
    nom = nom.strip()
    if not nom:
        raise ActionRefusee(_("Le nom de la catégorie est obligatoire."))
    if Categorie.objects.filter(nom__iexact=nom).exists():
        raise ActionRefusee(_("Une catégorie avec ce nom existe déjà."))
    try:
        return Categorie.objects.create(nom=nom, description=description.strip())
    except IntegrityError:
        raise ActionRefusee(_("Une catégorie avec ce nom existe déjà."))


@transaction.atomic
def basculer_categorie(categorie_id, acteur):
    """Active ou désactive une catégorie de ressources."""
    _exiger_role(acteur, Utilisateur.Role.ADMIN)
    cat = _verrouiller(Categorie, categorie_id)
    cat.active = not cat.active
    cat.save(update_fields=["active"])
    return cat


@transaction.atomic
def creer_signalement(auteur, *, motif, description="", don=None, demande=None):
    """Enregistre un signalement soumis par un utilisateur et alerte les administrateurs."""
    motif = motif.strip()
    if not motif:
        raise ActionRefusee(_("Le motif du signalement est obligatoire."))
    signalement = Signalement.objects.create(
        auteur=auteur,
        motif=motif,
        description=description.strip(),
        don=don,
        demande=demande,
    )
    for admin in Utilisateur.objects.filter(role=Utilisateur.Role.ADMIN, is_active=True):
        notifier(
            admin,
            "Nouveau signalement",
            f"{auteur.nom} a signalé un problème : {motif}.",
            reverse("admin_signalements"),
        )
    return signalement


@transaction.atomic
def traiter_signalement(signalement_id, acteur, statut):
    """Fait avancer le traitement d'un signalement par un administrateur."""
    _exiger_role(acteur, Utilisateur.Role.ADMIN)
    if statut not in (Signalement.Statut.EN_COURS, Signalement.Statut.TRAITE):
        raise ActionRefusee(_("Statut de signalement invalide."))
    signalement = _verrouiller(Signalement, signalement_id)
    if signalement.statut == Signalement.Statut.TRAITE:
        raise ActionRefusee(_("Ce signalement est déjà traité."))
    signalement.statut = statut
    signalement.traite_par = acteur
    signalement.save(update_fields=["statut", "traite_par"])
    notifier(
        signalement.auteur,
        f"Signalement {signalement.get_statut_display().lower()}",
        f"Votre signalement « {signalement.motif} » est maintenant : {signalement.get_statut_display()}.",
        reverse("dashboard"),
    )
    return signalement
