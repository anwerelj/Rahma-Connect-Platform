"""Affichage lisible des e-mails dans la console (développement, sans Mailtrap)."""
from django.core.mail.backends.console import EmailBackend as ConsoleEmailBackend


class EmailBackend(ConsoleEmailBackend):
    """
    Le backend de Django affiche l'e-mail encodé (quoted-printable) : les longues lignes
    y sont coupées par un « = », ce qui casse les liens. Ici, le texte est affiché tel quel.
    """

    def write_message(self, message):
        texte = (
            f"Subject: {message.subject}\n"
            f"From: {message.from_email}\n"
            f"To: {', '.join(message.to)}\n\n"
            f"{message.body}\n"
            f"{'-' * 79}\n"
        )
        # Une console Windows non UTF-8 ne sait pas écrire l'arabe : remplacer plutôt qu'échouer.
        encodage = getattr(self.stream, "encoding", None) or "utf-8"
        self.stream.write(texte.encode(encodage, errors="replace").decode(encodage))
