"""Petits utilitaires partagés par les modules de services."""

from django.utils.translation import gettext as _

from ..models import ProfilAssociation, Utilisateur
from .errors import Introuvable, PermissionRefusee

R = Utilisateur.Role


def _verrouiller(modele, pk):
    """Charge une ligne en la verrouillant (à appeler dans une transaction)."""
    try:
        return modele.objects.select_for_update().get(pk=pk)
    except modele.DoesNotExist:
        raise Introuvable()


def _exiger_role(acteur, *roles):
    if not acteur.has_role(*roles):
        raise PermissionRefusee()


def association_verifiee(user):
    """True pour une association vérifiée par un administrateur (ou pour l'admin)."""
    if user.is_admin:
        return True
    if user.role != R.ASSOCIATION:
        return False
    return ProfilAssociation.objects.filter(
        utilisateur=user, statut_verification=ProfilAssociation.Verification.VERIFIEE,
    ).exists()


def _exiger_association_verifiee(acteur, action=None):
    _exiger_role(acteur, R.ASSOCIATION)
    if not association_verifiee(acteur):
        raise PermissionRefusee(
            _("Votre association doit être vérifiée par un administrateur pour %(action)s.")
            % {"action": action or _("effectuer cette action")}
        )
