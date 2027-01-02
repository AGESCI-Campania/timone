"""Impostazioni comuni di Timone. Valori da variabili d'ambiente (.env / .env.dev)."""

import os
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import environ
from django.utils.csp import CSP

from timone.core.log import LOGGER_SILENZIOSI

BASE_DIR = Path(__file__).resolve().parent.parent.parent

env = environ.Env()
# In sviluppo e nei test le variabili stanno in .env.dev; in produzione arrivano solo da
# docker compose (.env), mai da .env.dev
if not os.environ.get("DJANGO_SETTINGS_MODULE", "").endswith(".prod"):
    environ.Env.read_env(BASE_DIR / ".env.dev", overwrite=False)

SECRET_KEY = env.str("DJANGO_SECRET_KEY")
DEBUG = env.bool("DJANGO_DEBUG", default=False)
ALLOWED_HOSTS = env.list("ALLOWED_HOSTS", default=["localhost", "127.0.0.1"])
CSRF_TRUSTED_ORIGINS = env.list("CSRF_TRUSTED_ORIGINS", default=[])
BASE_URL = env.str("BASE_URL", default="http://localhost:8000")

INSTALLED_APPS = [
    "timone.core",
    "timone.accounts",
    "timone.organizzazione",
    "timone.anagrafica",
    "timone.centri",
    "timone.eventi",
    "timone.bilanci",
    "timone.note_spese",
    "timone.pubblici",
    "timone.newsletter",
    "timone.gruppi_google",
    "timone.gestione_account",
    "timone.piattaforme",
    # Tema regionale: prima di allauth, altrimenti i suoi template non valgono
    "agesci_theme",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "allauth",
    "allauth.account",
    "allauth.mfa",
    "allauth.socialaccount",
    "allauth.socialaccount.providers.openid_connect",
    "hijack",
    "axes",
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
    "django.middleware.csp.ContentSecurityPolicyMiddleware",
    "allauth.account.middleware.AccountMiddleware",
    "hijack.middleware.HijackUserMiddleware",
    # Dopo hijack (che copia l'utente) e prima di chi usa request.user
    "timone.accounts.middleware.ImpersonificazioneMiddleware",
    "timone.core.middleware.ManutenzioneMiddleware",
    "timone.accounts.middleware.SecondoFattoreMiddleware",
    "axes.middleware.AxesMiddleware",  # per ultimo, come chiede django-axes
]

# CSP uguale in sviluppo, test e produzione (A-09): niente eval, blob: né codice inline.
# Bootstrap, font e script sono file statici del tema o di Timone: nessun sito esterno.
SECURE_CSP: dict[str, list[str]] = {
    "default-src": [CSP.NONE],
    "script-src": [CSP.SELF],
    "style-src": [CSP.SELF],
    "img-src": [CSP.SELF, "data:"],
    "font-src": [CSP.SELF],
    "connect-src": [CSP.SELF],
    "manifest-src": [CSP.SELF],
    "worker-src": [CSP.SELF],
    "object-src": [CSP.NONE],
    "base-uri": [CSP.SELF],
    "form-action": [CSP.SELF],
    "frame-ancestors": [CSP.NONE],
}
X_FRAME_OPTIONS = "DENY"

ROOT_URLCONF = "config.urls"
CSRF_FAILURE_VIEW = "timone.core.errori.csrf_non_valido"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "agesci_theme.context_processors.agesci_theme",
                "timone.core.impostazioni.contatti",
                "timone.core.impostazioni.versione",
                "timone.core.menu.menu",
                "timone.core.impostazioni.contesto",
            ],
        },
    }
]
FORM_RENDERER = "agesci_theme.forms.AgesciFormRenderer"

DATABASES = {"default": env.db("DATABASE_URL")}
DATABASES["default"]["CONN_MAX_AGE"] = env.int("DB_CONN_MAX_AGE", default=60)
DATABASES["default"]["CONN_HEALTH_CHECKS"] = True

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
LANGUAGE_CODE = "it"
LANGUAGES = [("it", "Italiano")]
TIME_ZONE = "Europe/Rome"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]
# Giustificativi e PDF (A-06): fuori da ogni URL pubblico. In produzione li serve l'nginx interno
# con X-Accel-Redirect (location /protetti/) dopo il controllo dei permessi in Django.
PRIVATE_MEDIA_ROOT = Path(env.str("PRIVATE_MEDIA_ROOT", default=str(BASE_DIR / "privati")))
STORAGES = {
    "default": {
        "BACKEND": "timone.core.storage.StoragePrivato",
        "OPTIONS": {"location": PRIVATE_MEDIA_ROOT},
    },
    # Nomi con hash anche per le icone della PWA (cache delle icone su iOS)
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}

# --- Tema regionale ---------------------------------------------------------------------
# Viola dell'icona (D-70): lo stesso colore è scritto nelle pagine d'errore statiche e nel manifest
AGESCI_THEME_BRANCA = "generico2"
AGESCI_THEME_NOME = "Timone"
AGESCI_THEME_SOTTOTITOLO = "La piattaforma amministrativa di AGESCI Regione Campania"
AGESCI_THEME_LOGO_NAVBAR = "timone/img/logo-testata.svg"
AGESCI_THEME_FAVICON_32 = "timone/img/pwa/icona-32.png"
AGESCI_THEME_FAVICON_16 = "timone/img/pwa/icona-16.png"
AGESCI_THEME_AVVISO_BROWSER = True

# --- Accesso (D-05) ---------------------------------------------------------------------
# Gli utenti entrano solo con Sestante. L'unico accesso con password è quello del superutente
# di emergenza: pagina /accesso-emergenza/, non collegata da nessuna parte, TOTP obbligatorio.
AUTH_USER_MODEL = "accounts.User"
AUTHENTICATION_BACKENDS = [
    "axes.backends.AxesStandaloneBackend",  # per primo: blocco dei tentativi ripetuti
    "timone.accounts.backends.EmergenzaBackend",
    "timone.accounts.backends.SestanteBackend",  # sessioni SSO: non accetta mai password
]
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 14},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
LOGIN_URL = "account_login"
LOGIN_REDIRECT_URL = "home"
ACCOUNT_LOGOUT_REDIRECT_URL = "home"
ACCOUNT_ADAPTER = "timone.accounts.adapters.TimoneAccountAdapter"
ACCOUNT_LOGIN_METHODS = {"email"}
# La registrazione è chiusa: allauth guarda qui anche per sapere se l'accesso usa la password
ACCOUNT_SIGNUP_FIELDS = ["email*", "password1*"]
ACCOUNT_USER_MODEL_USERNAME_FIELD = None
ACCOUNT_EMAIL_VERIFICATION = "none"
ACCOUNT_SESSION_REMEMBER = False
MFA_SUPPORTED_TYPES = ["totp", "recovery_codes"]
MFA_TOTP_ISSUER = "Timone"
MFA_ADAPTER = "timone.accounts.adapters.TimoneMFAAdapter"

# Sestante (D-06, contratto INTEGRAZIONE-SSO.md § 6.1). Senza credenziali il provider non esiste:
# pulsante nascosto e indirizzi di accesso in 404, il resto funziona.
SOCIAL_SESTANTE_CLIENT_ID = env.str("SOCIAL_SESTANTE_CLIENT_ID", default="")
SOCIAL_SESTANTE_CLIENT_SECRET = env.str("SOCIAL_SESTANTE_CLIENT_SECRET", default="")
# Solo in sviluppo si cambia (Authentik locale): in produzione l'issuer è fisso
SOCIAL_SESTANTE_SERVER_URL = env.str(
    "SOCIAL_SESTANTE_SERVER_URL", default="https://auth.agescicampania.net/application/o/timone/"
)
_indirizzo = urlsplit(SOCIAL_SESTANTE_SERVER_URL)
SESTANTE_ORIGINE = f"{_indirizzo.scheme}://{_indirizzo.netloc}"
# I browser controllano anche i redirect dopo l'invio di un modulo (linee guida § 6.1)
SECURE_CSP["form-action"].append(SESTANTE_ORIGINE)
SOCIALACCOUNT_PROVIDERS: dict = {}
if SOCIAL_SESTANTE_CLIENT_ID and SOCIAL_SESTANTE_CLIENT_SECRET:
    SOCIALACCOUNT_PROVIDERS["openid_connect"] = {
        "OAUTH_PKCE_ENABLED": True,
        "APPS": [
            {
                "provider_id": "sestante",
                "name": "SSO AGESCI Campania",
                "client_id": SOCIAL_SESTANTE_CLIENT_ID,
                "secret": SOCIAL_SESTANTE_CLIENT_SECRET,
                "settings": {
                    "server_url": SOCIAL_SESTANTE_SERVER_URL.rstrip("/"),
                    # avatar: immagine del profilo (contratto § 5.1)
                    "scope": ["openid", "profile", "email", "avatar"],
                },
            }
        ],
    }
# Account e piattaforme (D-79). Senza credenziali la pagina non esiste. Provider separato da quello
# dell'accesso: dà un token per le API di Sestante, con i permessi di chi è collegato
SESTANTE_ACCOUNT_CLIENT_ID = env.str("SESTANTE_ACCOUNT_CLIENT_ID", default="")
SESTANTE_ACCOUNT_CLIENT_SECRET = env.str("SESTANTE_ACCOUNT_CLIENT_SECRET", default="")
# Piattaforme che comunicano i ruoli locali (contratto INTEGRAZIONE-RUOLI.md delle linee guida):
# RUOLI_PIATTAFORME=tana,plancia e, per ognuna, RUOLI_TANA_NOME, RUOLI_TANA_URL, RUOLI_TANA_TOKEN
RUOLI_PIATTAFORME: list[dict[str, str]] = [
    {
        "codice": codice,
        "nome": env.str(f"RUOLI_{nome}_NOME", default=codice.capitalize()),
        "indirizzo": env.str(f"RUOLI_{nome}_URL", default=""),
        "token": env.str(f"RUOLI_{nome}_TOKEN", default=""),
    }
    for codice in dict.fromkeys(
        c.strip().lower() for c in env.list("RUOLI_PIATTAFORME", default=[]) if c.strip()
    )
    for nome in [codice.upper().replace("-", "_")]
]
SOCIALACCOUNT_ADAPTER = "timone.accounts.adapters.TimoneSocialAccountAdapter"
SOCIALACCOUNT_AUTO_SIGNUP = False  # solo Sestante crea utenti: lo decide l'adapter
SOCIALACCOUNT_EMAIL_REQUIRED = True
SOCIALACCOUNT_EMAIL_AUTHENTICATION = True
SOCIALACCOUNT_EMAIL_AUTHENTICATION_AUTO_CONNECT = True
SOCIALACCOUNT_LOGIN_ON_GET = True  # l'indirizzo di avvio usato dal dashboard di Sestante
SOCIALACCOUNT_STORE_TOKENS = False

# Impersonificazione per assistenza (D-07). L'avviso lo mostra base.html, non hijack
HIJACK_PERMISSION_CHECK = "timone.accounts.permessi.controllo_hijack"
HIJACK_INSERT_BEFORE = None

AXES_FAILURE_LIMIT = 10
AXES_COOLOFF_TIME = 1  # ore
AXES_LOCKOUT_PARAMETERS = [["username", "ip_address"]]
AXES_USERNAME_CALLABLE = "timone.accounts.backends.email_del_tentativo"
AXES_CLIENT_IP_CALLABLE = "timone.core.rete.ip_client"
AXES_LOCKOUT_CALLABLE = "timone.core.errori.troppi_tentativi"
# Dietro Caddy e l'nginx interno l'IP del client si legge da X-Forwarded-For (prod.py)
DIETRO_PROXY = False

# --- Email ------------------------------------------------------------------------------
# Come spedire, da quale casella e a chi mandare gli avvisi degli errori si decide in Impostazioni,
# dal sito: `timone.core.configurazione`
MAILERS: dict[str, dict[str, Any]] = {"default": {"BACKEND": "timone.core.mail.PostaConfigurata"}}
# Mailpit, per le prove: il servizio del compose, mai pubblicato. Indirizzi fissi, non da .env:
# un valore sbagliato manderebbe altrove le email o le richieste della sua pagina
MAILPIT_SMTP = ("mailpit", 1025)
MAILPIT_WEB = "http://mailpit:8025"

# Pagina di debug: nasconde anche le impostazioni con «chiave» nel nome
DEFAULT_EXCEPTION_REPORTER_FILTER = "timone.core.log.FiltroSegreti"

# --- Segreti generati da installa.sh -----------------------------------------------------
TIMONE_CHIAVE_CIFRATURA = env.str(
    "TIMONE_CHIAVE_CIFRATURA", default=""
)  # IBAN e chiavi dei servizi
VAPID_PUBLIC_KEY = env.str("VAPID_PUBLIC_KEY", default="")
VAPID_PRIVATE_KEY = env.str("VAPID_PRIVATE_KEY", default="")

# --- Aggiornamento dal web (D-75) --------------------------------------------------------
# Bind mount di /opt/timone/aggiornamenti: Django scrive solo richiesta.json, l'host la esegue
AGGIORNAMENTI_DIR = Path(env.str("AGGIORNAMENTI_DIR", default=str(BASE_DIR / "aggiornamenti")))
AGGIORNAMENTI_CONTROLLO_RELEASE = env.bool("AGGIORNAMENTI_CONTROLLO_RELEASE", default=False)

# --- Stato delle piattaforme (D-81) -------------------------------------------------------
# Lo scrive ogni ora scripts/stato-piattaforme.sh sull'host; qui è montato in sola lettura
STATO_PIATTAFORME_FILE = Path(
    env.str("STATO_PIATTAFORME_FILE", default=str(BASE_DIR / "stato-piattaforme" / "stato.json"))
)

# --- Note spese (D-03, D-20) -------------------------------------------------------------
NOTE_SPESE_PIATTAFORMA = "timone.note_spese.piattaforma_timone.PiattaformaTimone"

# --- Scheduler (A-02) -------------------------------------------------------------------
SCHEDULER_INTERVALLO = env.int("SCHEDULER_INTERVALLO", default=300)  # secondi
SCHEDULER_BATTITO = Path(env.str("SCHEDULER_BATTITO", default="/tmp/timone-scheduler-battito"))

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"semplice": {"format": "{asctime} {levelname} {name}: {message}", "style": "{"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "semplice"}},
    "root": {"handlers": ["console"], "level": "INFO"},
    "loggers": LOGGER_SILENZIOSI,
}
