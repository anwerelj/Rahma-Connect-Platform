class ActionRefusee(Exception):
    """Levée quand une règle métier interdit l'action demandée.

    Le message est destiné à l'utilisateur : les vues web l'affichent en
    message flash, l'API le renvoie avec un code 400 (ou 403 pour
    PermissionRefusee).
    """

    default_message = "Cette action n'est pas disponible pour cet élément."

    def __init__(self, message=None):
        super().__init__(message or self.default_message)
        self.message = message or self.default_message


class PermissionRefusee(ActionRefusee):
    default_message = "Action non autorisée pour votre rôle."


class Introuvable(ActionRefusee):
    default_message = "Élément introuvable."
