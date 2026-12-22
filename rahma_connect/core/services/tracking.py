"""
Traçabilité (BF11) et notifications (BF7).

Chaque changement de statut passe par `changer_statut`, qui enregistre
l'historique. `notifier` crée une notification dans l'application et,
optionnellement, envoie un e-mail, dans la langue du destinataire (BF12).
"""

import logging

from django.conf import settings
from django.core.mail import send_mail
from django.utils.translation import gettext as _
from django.utils.translation import override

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


def langue_de(utilisateur):
    """Langue dans laquelle écrire à cet utilisateur."""
    return utilisateur.langue or settings.LANGUAGE_CODE


def ecrire_a(utilisateur, sujet, corps):
    """E-mail avec formules de politesse. À appeler dans `override(langue_de(utilisateur))`."""
    bonjour = _("Bonjour %(nom)s,") % {"nom": utilisateur.nom}
    envoyer_email(
        f"[Rahma Connect] {sujet}",
        f"{bonjour}\n\n{corps}\n\n{_('Cordialement,')}\n{_("L'équipe Rahma Connect")}",
        [utilisateur.email],
    )


def notifier(destinataire, titre, message="", lien="", email=False, **valeurs):
    """
    Notifie un utilisateur dans SA langue, pas dans celle de l'auteur de l'action.

    `titre` et `message` sont des textes gettext_lazy ; `valeurs` remplit leurs %(nom)s
    (une valeur gettext_lazy est traduite elle aussi). Le texte est enregistré déjà traduit.
    """
    if destinataire is None:
        return None
    with override(langue_de(destinataire)):
        valeurs = {nom: str(valeur) for nom, valeur in valeurs.items()}
        titre, message = str(titre) % valeurs, str(message) % valeurs
        notif = Notification.objects.create(
            destinataire=destinataire, titre=titre[:Notification._meta.get_field("titre").max_length],
            message=message, lien=lien,
        )
        if email and destinataire.email:
            ecrire_a(destinataire, titre, message)
    return notif
