import os
from datetime import timedelta
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

# Chargement du fichier .env local (voir .env.example)
env_file = BASE_DIR / ".env"
if env_file.is_file():
    with open(env_file, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip("'\""))


def env_bool(name, default=False):
    return os.getenv(name, str(default)).strip().lower() in ("1", "true", "yes", "on")


# Clé secrète : à définir dans .env en production.
SECRET_KEY = os.getenv("SECRET_KEY", "dev-only-change-me-rahma-connect")

# Mode développement (mettre DEBUG=False dans .env en production)
DEBUG = env_bool("DEBUG", True)

# Prévision des besoins : tant que l'historique réel est trop court, montrer un jeu de
# données de démonstration (signalé comme tel). Désactivé par défaut en production.
PREVISIONS_DEMO = env_bool("PREVISIONS_DEMO", DEBUG)

ALLOWED_HOSTS = [h.strip() for h in os.getenv("ALLOWED_HOSTS", "*").split(",") if h.strip()]


INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",          # système d'authentification Django
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",      # les messages flash (succès, erreur...)
    "django.contrib.staticfiles",   # sert les fichiers CSS/JS
    "rest_framework",               # API REST pour l'application mobile
    "rest_framework_simplejwt.token_blacklist",  # déconnexion JWT (refresh tokens révoqués)
    "core",
]


MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.locale.LocaleMiddleware",  # langue : cookie du sélecteur, sinon celle du navigateur
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]


ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                # Ajoute le rôle et le menu à chaque page.
                "core.context_processors.rahma",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"


# SQLite en développement. PostgreSQL (prévu par le cahier des charges)
# pourra être branché ici plus tard sans changer le reste du code.
DATABASE_PATH = Path(os.getenv("RAHMA_DATABASE_PATH", str(BASE_DIR / "db.sqlite3")))
if not DATABASE_PATH.is_absolute():
    DATABASE_PATH = BASE_DIR / DATABASE_PATH

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": DATABASE_PATH,
    }
}


# ---------------------------------------------------------------------------
# Authentification
# ---------------------------------------------------------------------------

# Notre modèle utilisateur personnalisé (connexion par e-mail + rôle).
AUTH_USER_MODEL = "core.Utilisateur"

LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "dashboard"
LOGOUT_REDIRECT_URL = "login"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 8}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# Les sessions sont stockées dans des fichiers (dossier .sessions/).
(BASE_DIR / ".sessions").mkdir(exist_ok=True)
SESSION_ENGINE = "django.contrib.sessions.backends.file"
SESSION_FILE_PATH = str(BASE_DIR / ".sessions")


# ---------------------------------------------------------------------------
# API REST (Django REST Framework + JWT pour l'application mobile)
# ---------------------------------------------------------------------------

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework_simplejwt.authentication.JWTAuthentication",
        "rest_framework.authentication.SessionAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 20,
    # Anti force brute / anti spam sur les points d'entrée d'authentification
    # (appliqué via ScopedRateThrottle dans core/api/views.py).
    "DEFAULT_THROTTLE_RATES": {
        "auth": os.getenv("THROTTLE_AUTH", "10/min"),
        "password_reset": os.getenv("THROTTLE_PASSWORD_RESET", "5/hour"),
    },
}

# Même protection pour les pages web (core/ratelimit.py) : (max, période en s).
RATE_LIMITS = {
    "login": (10, 5 * 60),           # 10 échecs de connexion / 5 min par IP
    "register": (10, 60 * 60),       # 10 inscriptions / heure par IP
    "password_reset": (5, 60 * 60),  # 5 demandes de réinitialisation / heure par IP
}

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=int(os.getenv("JWT_ACCESS_MINUTES", "30"))),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=int(os.getenv("JWT_REFRESH_DAYS", "7"))),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "UPDATE_LAST_LOGIN": True,
    "AUTH_HEADER_TYPES": ("Bearer",),
}


# Paramètres régionaux du projet.
LANGUAGE_CODE = "fr"
# Interface multilingue (BF12). Traductions : core/locale/, voir README.
LANGUAGES = [("fr", "Français"), ("ar", "العربية")]
LANGUAGE_COOKIE_AGE = 365 * 24 * 60 * 60
LANGUAGE_COOKIE_SAMESITE = "Lax"
TIME_ZONE = "Africa/Tunis"
USE_I18N = True
USE_TZ = True


# ---------------------------------------------------------------------------
# E-mails (Mailtrap). Sans identifiants dans .env, les e-mails sont
# affichés dans la console au lieu d'être envoyés.
# ---------------------------------------------------------------------------
EMAIL_HOST_USER = os.getenv("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.getenv("EMAIL_HOST_PASSWORD", "")
if EMAIL_HOST_USER:
    EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
    EMAIL_HOST = os.getenv("EMAIL_HOST", "sandbox.smtp.mailtrap.io")
    EMAIL_PORT = int(os.getenv("EMAIL_PORT", "2525"))
    EMAIL_USE_TLS = True
else:
    EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
DEFAULT_FROM_EMAIL = os.getenv("DEFAULT_FROM_EMAIL", "Rahma Connect <noreply@rahma-connect.tn>")


STATIC_URL = "static/"

# Fichiers envoyés par les utilisateurs (photos des dons).
# En production, ils doivent être servis par le serveur web (nginx...), pas par Django.
MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "media"
DON_PHOTO_MAX_OCTETS = 5 * 1024 * 1024   # 5 Mo par photo
DON_PHOTO_MAX_PIXELS = 1600              # côté le plus long après redimensionnement

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"


# Tests plus rapides : hachage de mot de passe léger (uniquement pendant "manage.py test").
import sys  # noqa: E402

if len(sys.argv) > 1 and sys.argv[1] == "test":
    PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
