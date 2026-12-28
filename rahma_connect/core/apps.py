import os
import sys

from django.apps import AppConfig
from django.conf import settings


class CoreConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "core"

    def ready(self):
        # Au démarrage du serveur, indiquer la base active : sans .env, c'est SQLite.
        # Avec le rechargement automatique, seul le processus enfant (RUN_MAIN) l'affiche.
        if "runserver" in sys.argv and (os.environ.get("RUN_MAIN") == "true" or "--noreload" in sys.argv):
            print(description_base(settings.DATABASES["default"]), flush=True)


def description_base(base):
    """Base de données active, sans identifiant ni mot de passe."""
    if base["ENGINE"].endswith("postgresql"):
        return f"Base de donnees : PostgreSQL ({base['NAME']} sur {base['HOST']}:{base['PORT']})"
    return f"Base de donnees : SQLite ({os.path.basename(str(base['NAME']))}) - POSTGRES_DB est vide dans .env"
