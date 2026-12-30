"""Sviluppo: Django sull'host, PostgreSQL in Docker (docker-compose.dev.yml)."""

from .base import *  # noqa: F401,F403
from .base import STORAGES, env

DEBUG = env.bool("DJANGO_DEBUG", default=True)
# Email in console; con EMAIL_MAILPIT=true a Mailpit (docker-compose.dev.yml)
if env.bool("EMAIL_MAILPIT", default=False):
    MAILERS = {
        "default": {
            "BACKEND": "django.core.mail.backends.smtp.EmailBackend",
            "OPTIONS": {
                "host": "localhost",
                "port": env.int("TIMONE_SMTP_PORT", default=1026),
                "use_tls": False,
            },
        }
    }
else:
    MAILERS = {"default": {"BACKEND": "django.core.mail.backends.console.EmailBackend"}}
STORAGES = {
    **STORAGES,
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}
