"""Impostazioni di Prenotazioni. Tutto ciò che cambia sul server sta in .env."""
import os
import sys
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from django.core.management.utils import get_random_secret_key

BASE_DIR = Path(__file__).resolve().parent.parent


def _load_env(path):
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


_load_env(BASE_DIR / ".env")

# Database, foto e chiave segreta: è l'unica cartella da salvare nei backup.
DATA_DIR = Path(os.environ.get("PRENOTAZIONI_DATA", BASE_DIR / "data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)


def _secret_key():
    if os.environ.get("PRENOTAZIONI_SECRET_KEY"):
        return os.environ["PRENOTAZIONI_SECRET_KEY"]
    path = DATA_DIR / "secret_key"
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        return path.read_text().strip()
    with os.fdopen(fd, "w") as f:
        key = get_random_secret_key()
        f.write(key)
    return key


SECRET_KEY = _secret_key()
DEBUG = os.environ.get("PRENOTAZIONI_DEBUG", "0") == "1"
TESTING = "test" in sys.argv

# Dominio pubblico, senza https:// (più domini separati da virgola).
HOSTS = [h.strip() for h in os.environ.get("PRENOTAZIONI_HOST", "").split(",") if h.strip()]
ALLOWED_HOSTS = ["*"] if DEBUG else ["localhost", "127.0.0.1", *HOSTS]
CSRF_TRUSTED_ORIGINS = [f"https://{h}" for h in HOSTS]
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

# Password unica per entrare, al posto degli account. Sul server è obbligatoria.
PRENOTAZIONI_PASSWORD = "" if TESTING else os.environ.get("PRENOTAZIONI_PASSWORD", "").strip()
if not (PRENOTAZIONI_PASSWORD or DEBUG or TESTING):
    raise ImproperlyConfigured("Manca la password: scrivi PRENOTAZIONI_PASSWORD=... nel file .env")

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "whitenoise.runserver_nostatic",
    "django.contrib.staticfiles",
    "viaggi",
    # Dopo viaggi, che ne cambia l'intestazione.
    "django.contrib.admin.apps.SimpleAdminConfig",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "viaggi.accesso.PasswordMiddleware",
]

ROOT_URLCONF = "prenotazioni.urls"
WSGI_APPLICATION = "prenotazioni.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": DATA_DIR / "prenotazioni.sqlite3",
        # Le scritture prendono subito il lock: due salvataggi insieme si mettono in fila.
        "OPTIONS": {"transaction_mode": "IMMEDIATE", "timeout": 10},
    }
}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LANGUAGE_CODE = "it"
TIME_ZONE = "Europe/Rome"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
MEDIA_ROOT = DATA_DIR / "foto"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"
        if DEBUG or TESTING
        else "whitenoise.storage.CompressedManifestStaticFilesStorage"
    },
}

SESSION_COOKIE_AGE = 60 * 60 * 24 * 60
SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = bool(HOSTS) and not DEBUG
