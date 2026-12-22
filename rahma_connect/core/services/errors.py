from django.utils.translation import gettext_lazy as _


class ActionRefusee(Exception):
    """Levée quand une règle métier interdit l'action demandée.

    Le message est destiné à l'utilisateur : les vues web l'affichent en
    message flash, l'API le renvoie avec un code 400 (ou 403 pour
    PermissionRefusee).
    """

    default_message = _("Cette action n'est pas disponible pour cet élément.")

    def __init__(self, message=None):
        self.message = str(message or self.default_message)  # dans la langue active
        super().__init__(self.message)


class PermissionRefusee(ActionRefusee):
    default_message = _("Action non autorisée pour votre rôle.")


class Introuvable(ActionRefusee):
    default_message = _("Élément introuvable.")
