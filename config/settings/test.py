"""Test (pytest): PostgreSQL come in sviluppo, servizi esterni spenti."""

from .base import *  # noqa: F401,F403

DEBUG = False
OPENROUTESERVICE_API_KEY = ""  # mai chiamate vere: i test simulano il servizio
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
MAILERS = {"default": {"BACKEND": "django.core.mail.backends.locmem.EmailBackend"}}
# Mai la chiave vera, anche se è in .env.dev
GRUPPI_SERVICE_ACCOUNT_JSON = GRUPPI_SERVICE_ACCOUNT_FILE = GRUPPI_PROPRIETARIO = ""
GRUPPI_DOMINIO = "example.org"
ONESIGNAL_EVENTI_SEGRETO = ""
TIMONE_CHIAVE_CIFRATURA = "chiave-di-prova"
DRIVE_SERVICE_ACCOUNT_JSON = DRIVE_SERVICE_ACCOUNT_FILE = DRIVE_CONDIVISO_ID = ""
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}
# Mai chiamate reali: anche se .env.dev contiene credenziali, qui i servizi esterni sono spenti
SOCIALACCOUNT_PROVIDERS = {}
SOCIAL_SESTANTE_CLIENT_ID = SOCIAL_SESTANTE_CLIENT_SECRET = ""
SESTANTE_INVITI_TOKEN = ""
VAPID_PUBLIC_KEY = VAPID_PRIVATE_KEY = ""
DEFAULT_FROM_EMAIL = "timone@example.org"
