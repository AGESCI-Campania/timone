"""Test (pytest): PostgreSQL come in sviluppo, servizi esterni spenti."""

from pathlib import Path

from .base import *  # noqa: F401,F403

DEBUG = False
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
MAILERS = {"default": {"BACKEND": "django.core.mail.backends.locmem.EmailBackend"}}
TIMONE_CHIAVE_CIFRATURA = "chiave-di-prova"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}
# Mai chiamate reali: anche se .env.dev contiene credenziali, qui i servizi esterni sono spenti
SOCIALACCOUNT_PROVIDERS = {}
SOCIAL_SESTANTE_CLIENT_ID = SOCIAL_SESTANTE_CLIENT_SECRET = ""
SESTANTE_ACCOUNT_CLIENT_ID = SESTANTE_ACCOUNT_CLIENT_SECRET = ""
RUOLI_PIATTAFORME = []
STATO_PIATTAFORME_FILE = Path("/non-esiste/stato.json")
VAPID_PUBLIC_KEY = VAPID_PRIVATE_KEY = ""
DEFAULT_FROM_EMAIL = "timone@example.org"
