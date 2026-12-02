"""
Traçabilité (BF11) et notifications (BF7).

Chaque changement de statut passe par `changer_statut`, qui enregistre
l'historique. `notifier` crée une notification dans l'application et,
optionnellement, envoie un e-mail.
"""

import logging

from django.conf import settings
from django.core.mail import send_mail

from ..models import HistoriqueStatut, Notification

logger = logging.getLogger(__name__)

_OBJET_TYPES = {
    "Don": HistoriqueStatut.Objet.DON,
    "DemandeAide": HistoriqueStatut.Objet.DEMANDE,
    "Reservation": HistoriqueStatut.Objet.RESERVATION,
    "Mission": HistoriqueStatut.Objet.MISSION,
}


def enregistrer_historique(obj, ancien, nouveau, acteur=None, commentaire=""):
    return HistoriqueStatut.objects.create(
        objet_type=_OBJET_TYPES[type(obj).__name__],
        objet_id=obj.pk,
        ancien_statut=ancien or "",
        nouveau_statut=nouveau,
        acteur=acteur,
        commentaire=commentaire,
    )


def changer_statut(obj, nouveau, acteur=None, commentaire="", champs=()):
    """Change le statut d'un objet, le sauvegarde et trace le changement."""
    ancien = obj.statut
    obj.statut = nouveau
    obj.save(update_fields=["statut", *champs])
    enregistrer_historique(obj, ancien, nouveau, acteur, commentaire)
    return obj


def historique(obj):
    return HistoriqueStatut.objects.filter(
        objet_type=_OBJET_TYPES[type(obj).__name__], objet_id=obj.pk,
    ).select_related("acteur")


def envoyer_email(sujet, message, destinataires):
    """Envoie un e-mail sans jamais faire échouer l'action métier."""
    try:
        send_mail(sujet, message, settings.DEFAULT_FROM_EMAIL, destinataires, fail_silently=False)
    except Exception:  # réseau, identifiants Mailtrap...
        logger.exception("Échec d'envoi d'e-mail à %s (%s)", destinataires, sujet)


def notifier(destinataire, titre, message="", lien="", email=False):
    if destinataire is None:
        return None
    notif = Notification.objects.create(destinataire=destinataire, titre=titre, message=message, lien=lien)
    if email and destinataire.email:
        envoyer_email(
            f"[Rahma Connect] {titre}",
            f"Bonjour {destinataire.nom},\n\n{message}\n\nCordialement,\nL'équipe Rahma Connect",
            [destinataire.email],
        )
    return notif
