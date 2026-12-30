"""manage.py scheduler — processo del servizio `scheduler` del compose (A-02).

Ogni SCHEDULER_INTERVALLO secondi esegue i lavori periodici e aggiorna il file di battito
SCHEDULER_BATTITO, controllato dal healthcheck del servizio.
"""

import logging
import signal
import threading
from collections.abc import Callable

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandParser
from django.db import close_old_connections

from timone.core.log import ruota_log

log = logging.getLogger("timone.scheduler")


def sessioni_scadute() -> None:
    call_command("clearsessions")


# Funzioni senza argomenti e ripetibili senza effetti
LAVORI: list[Callable[[], object]] = [sessioni_scadute, ruota_log]


def esegui_lavori() -> None:
    for lavoro in LAVORI:
        try:
            lavoro()
        except Exception:  # un lavoro che fallisce non deve fermare gli altri
            log.exception("Lavoro %s non riuscito", getattr(lavoro, "__name__", lavoro))


class Command(BaseCommand):
    help = "Esegue i lavori periodici di Timone."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--una-volta", action="store_true", help="Un solo giro, poi esce.")

    def handle(self, *args, una_volta: bool, **options) -> None:
        fermato = threading.Event()
        if not una_volta:
            for segnale in (signal.SIGTERM, signal.SIGINT):
                signal.signal(segnale, lambda *_: fermato.set())
        log.info("Scheduler avviato (intervallo %s s).", settings.SCHEDULER_INTERVALLO)
        while not fermato.is_set():
            close_old_connections()
            esegui_lavori()
            settings.SCHEDULER_BATTITO.touch()
            if una_volta:
                break
            fermato.wait(settings.SCHEDULER_INTERVALLO)
        log.info("Scheduler fermato.")
