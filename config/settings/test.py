"""Test (pytest): PostgreSQL come in sviluppo, servizi esterni spenti."""

from .base import *  # noqa: F401,F403

DEBUG = False
OPENROUTESERVICE_API_KEY = ""  # mai chiamate vere: i test simulano il servizio
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
MAILERS = {"default": {"BACKEND": "django.core.mail.backends.locmem.EmailBackend"}}
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}
