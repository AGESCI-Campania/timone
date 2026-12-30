"""Logging di produzione: file, console ed email agli amministratori senza i 503."""

import datetime
import logging
import re
import traceback
from pathlib import Path
from typing import Any

from django.conf import settings
from django.utils.safestring import SafeString
from django.views.debug import ExceptionReporter, SafeExceptionReporterFilter

NOME_FILE = "timone.log"
DIMENSIONE_MASSIMA = 5 * 1024 * 1024
FILE_CONSERVATI = 5

# Librerie che a livello INFO scrivono indirizzi email (hijack) o URL con token (httpx: la revoca
# di un invito ha il token nel percorso)
LOGGER_SILENZIOSI: dict[str, Any] = {
    nome: {"level": "WARNING"}
    for nome in (
        "hijack",
        "httpx",
        "httpcore",
        "urllib3",
        "weasyprint",  # a INFO questi tre scrivono ogni passo del PDF
        "weasyprint.progress",
        "fontTools",
    )
}


class FiltroSegreti(SafeExceptionReporterFilter):
    """Django riconosce i segreti dal nome in inglese: qui si aggiunge «chiave»."""

    hidden_settings = re.compile(
        SafeExceptionReporterFilter.hidden_settings.pattern + "|CHIAVE", re.IGNORECASE
    )


class RapportoEssenziale(ExceptionReporter):
    """Email d'errore: solo il punto del codice e il tipo di eccezione.

    Il rapporto di Django allega impostazioni, dati inviati e variabili locali: finirebbero nella
    posta la chiave degli IBAN, password e dati personali. Il messaggio dell'eccezione, che può
    contenerne, resta solo nel log del server.
    """

    def get_traceback_text(self) -> SafeString:
        if self.exc_type is None:
            return SafeString("")
        nome = getattr(self.exc_type, "__name__", str(self.exc_type))
        righe = "".join(traceback.format_tb(self.tb))
        return SafeString(f"{righe}{nome} (messaggio nel log del server)")  # testo, non HTML


def ruota_log() -> None:
    """Rotazione fatta solo dallo scheduler: più processi che ruotano lo stesso file perdono righe.
    Tutti scrivono con WatchedFileHandler, che riapre il file quando cambia."""
    cartella = getattr(settings, "LOG_DIR", None)
    if cartella is None:
        return
    corrente = Path(cartella) / NOME_FILE
    if not corrente.exists() or corrente.stat().st_size < DIMENSIONE_MASSIMA:
        return
    for n in range(FILE_CONSERVATI - 1, 0, -1):
        vecchio = corrente.with_name(f"{NOME_FILE}.{n}")
        if vecchio.exists():
            vecchio.replace(corrente.with_name(f"{NOME_FILE}.{n + 1}"))
    corrente.replace(corrente.with_name(f"{NOME_FILE}.1"))


def elimina_log_vecchi(limite: datetime.datetime) -> int:
    """I file già ruotati, scritti l'ultima volta prima del limite. Quello in uso non si tocca."""
    cartella = getattr(settings, "LOG_DIR", None)
    if cartella is None:
        return 0
    vecchi = [
        file
        for file in Path(cartella).glob(f"{NOME_FILE}.*")
        if file.stat().st_mtime < limite.timestamp()
    ]
    for file in vecchi:
        file.unlink()
    return len(vecchi)


def non_manutenzione(record: logging.LogRecord) -> bool:
    """Scarta le risposte 503: le dà solo la pagina di manutenzione, voluta durante gli
    aggiornamenti; senza filtro ogni richiesta (es. il service worker) manda una email."""
    return getattr(record, "status_code", None) != 503


def configurazione(cartella: Path) -> dict[str, Any]:
    """LOGGING di produzione.

    Il logger `django` va ridefinito: la configurazione di default di Django gli lascia un
    proprio `mail_admins` senza il filtro dei 503, e gli errori di `django.request` vi
    risalgono (email doppie, e quelle della manutenzione comunque inviate).
    """
    return {
        "version": 1,
        "disable_existing_loggers": False,
        "formatters": {
            "semplice": {"format": "{asctime} {levelname} {name}: {message}", "style": "{"}
        },
        "filters": {
            "non_manutenzione": {
                "()": "django.utils.log.CallbackFilter",
                "callback": "ext://timone.core.log.non_manutenzione",
            }
        },
        "handlers": {
            "console": {"class": "logging.StreamHandler", "formatter": "semplice"},
            "file": {
                "class": "logging.handlers.WatchedFileHandler",
                "filename": str(cartella / NOME_FILE),
                "formatter": "semplice",
            },
            "mail_admins": {
                "class": "django.utils.log.AdminEmailHandler",
                "level": "ERROR",
                "filters": ["non_manutenzione"],
                "reporter_class": "timone.core.log.RapportoEssenziale",
            },
        },
        "root": {"handlers": ["console", "file"], "level": "INFO"},
        "loggers": {
            # Solo verso root (console e file): niente gestori di default
            "django": {"handlers": [], "level": "INFO", "propagate": True},
            "django.request": {"handlers": ["mail_admins"], "level": "ERROR", "propagate": True},
            **LOGGER_SILENZIOSI,
        },
    }
