from getpass import getpass

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from core.models import Utilisateur


class Command(BaseCommand):
    help = "Définit le mot de passe d'un compte administrateur existant."

    def add_arguments(self, parser):
        parser.add_argument("email", nargs="?", default="admin@rahma.tn")

    def handle(self, *args, **options):
        email = options["email"].strip()
        try:
            admin = Utilisateur.objects.get(email__iexact=email, role=Utilisateur.Role.ADMIN)
        except Utilisateur.DoesNotExist:
            raise CommandError(f"Aucun compte administrateur trouvé pour {email}. Utilisez « manage.py seed --admin-email {email} ».")

        password = getpass("Nouveau mot de passe : ")
        confirmation = getpass("Confirmer le mot de passe : ")
        if password != confirmation:
            raise CommandError("Les deux mots de passe ne correspondent pas.")
        try:
            validate_password(password, admin)
        except ValidationError as e:
            raise CommandError(" ".join(e.messages))

        admin.set_password(password)
        admin.save(update_fields=["password"])
        self.stdout.write(self.style.SUCCESS(f"Mot de passe défini pour {admin.email}."))
