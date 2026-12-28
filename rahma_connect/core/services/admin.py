"""Services d'administration et de modération (BF8)."""

from django.db import IntegrityError, transaction
from django.db.models import BooleanField, Exists, ExpressionWrapper, OuterRef
from django.urls import reverse
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from ..models import (
    Besoin, Categorie, DemandeAide, Don, Mission, ProfilBeneficiaire, Reservation, Signalement, Stock, Utilisateur,
)
from ._commun import _exiger_role, _verrouiller
from .accounts import _PROFILS, ROLES_INSCRIPTION, assurer_profil, revoquer_jetons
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


# Données liées au rôle d'un compte : s'il en existe une seule, le rôle ne peut plus changer.
_ACTIVITE = (
    (Don, "donateur"), (DemandeAide, "beneficiaire"), (DemandeAide, "association"), (Besoin, "association"),
    (Reservation, "association"), (Stock, "association"), (Mission, "association"), (Mission, "livreur"),
    (ProfilBeneficiaire, "association"),
)


def comptes_avec_activite(qs=None):
    """Comptes avec `a_activite` : True si le compte a déjà des données liées à son rôle."""
    activite = None
    for modele, champ in _ACTIVITE:
        existe = Exists(modele.objects.filter(**{champ: OuterRef("pk")}))
        activite = existe if activite is None else activite | existe
    qs = Utilisateur.objects.all() if qs is None else qs
    return qs.annotate(a_activite=ExpressionWrapper(activite, output_field=BooleanField()))


@transaction.atomic
def changer_role(user_id, role, acteur):
    """
    Change le rôle d'un compte sans activité (jamais vers ou depuis administrateur).

    Le profil de l'ancien rôle est supprimé : une association qui change de rôle puis
    redevient association doit être vérifiée de nouveau.
    """
    _exiger_role(acteur, Utilisateur.Role.ADMIN)
    if role not in dict(ROLES_INSCRIPTION):
        raise ActionRefusee(_("Rôle invalide."))
    cible = _verrouiller(Utilisateur, user_id)
    if cible.is_admin:
        raise ActionRefusee(_("Le rôle d'un administrateur ne peut pas être modifié."))
    if cible.role == role:
        raise ActionRefusee(_("Ce compte a déjà ce rôle."))
    if comptes_avec_activite().get(pk=cible.pk).a_activite:
        raise ActionRefusee(_("Ce compte a déjà une activité (dons, demandes, réservations, livraisons ou stock) : "
                              "son rôle ne peut plus être modifié."))
    ancien_profil = _PROFILS.get(cible.role)
    if ancien_profil is not None:
        ancien_profil.objects.filter(utilisateur=cible).delete()
    cible.role = role
    cible.save(update_fields=["role"])
    cible = Utilisateur.objects.get(pk=cible.pk)  # oublie l'ancien profil gardé en mémoire
    assurer_profil(cible)
    revoquer_jetons(cible)  # l'app mobile redemande la connexion et affiche le bon espace
    notifier(cible, gettext_lazy("Votre rôle a changé"),
             gettext_lazy("Un administrateur a changé votre rôle : vous êtes maintenant « %(role)s »."),
             reverse("dashboard"), email=True, role=Utilisateur.Role(role).label)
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
            gettext_lazy("Nouveau signalement"),
            gettext_lazy("%(nom)s a signalé un problème : %(motif)s."),
            reverse("admin_signalements"),
            nom=auteur.nom, motif=motif,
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
        gettext_lazy("Signalement traité") if statut == Signalement.Statut.TRAITE
        else gettext_lazy("Signalement en cours de traitement"),
        gettext_lazy("Votre signalement « %(motif)s » est maintenant : %(statut)s."),
        reverse("dashboard"),
        motif=signalement.motif, statut=Signalement.Statut(statut).label,
    )
    return signalement
