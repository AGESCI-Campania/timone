"""Test (pytest): PostgreSQL come in sviluppo, servizi esterni spenti."""

from .base import *  # noqa: F401,F403

DEBUG = False
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
MAILERS = {"default": {"BACKEND": "django.core.mail.backends.locmem.EmailBackend"}}
# Mai la chiave vera, anche se è in .env.dev
GRUPPI_SERVICE_ACCOUNT_JSON = GRUPPI_SERVICE_ACCOUNT_FILE = GRUPPI_PROPRIETARIO = ""
GRUPPI_DOMINIO = "example.org"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}
