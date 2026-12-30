"""Produzione: dietro Caddy (agesci-campania-web-frontend) e l'nginx interno, solo HTTP.

Regole: docs/INTEGRAZIONE.md del repo agesci-campania-web-frontend (§ 2.4–2.5).
"""

from pathlib import Path

from timone.core.log import configurazione as configurazione_logging

from .base import *  # noqa: F401,F403
from .base import BASE_DIR, env

# Caddy → nginx interno: lo schema originale arriva in X-Forwarded-Proto
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
USE_X_FORWARDED_HOST = True
SECURE_SSL_REDIRECT = True
# Il healthcheck chiama /healthz/ in HTTP dentro il container
SECURE_REDIRECT_EXEMPT = [r"^healthz/$"]
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_HSTS_SECONDS = 31536000
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = True
DIETRO_PROXY = True
AGGIORNAMENTI_CONTROLLO_RELEASE = True  # controllo giornaliero dell'ultima release su GitHub

# Nel database, condivisa tra i processi: contiene i limiti sui tentativi e i codici TOTP già usati.
# Con poche voci ammesse basterebbero molti accessi falliti per far cancellare i contatori.
# La tabella la crea l'entrypoint (createcachetable).
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.db.DatabaseCache",
        "LOCATION": "cache_timone",
        "OPTIONS": {"MAX_ENTRIES": 100_000},
    }
}

LOG_DIR = Path(env.str("LOG_DIR", default=str(BASE_DIR / "logs")))
LOG_DIR.mkdir(parents=True, exist_ok=True)
LOGGING = configurazione_logging(LOG_DIR)
