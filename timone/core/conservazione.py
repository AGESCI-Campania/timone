"""Conservazione dei dati (A-08): ogni modulo registra le proprie regole da `ready()`.

Una volta al giorno lo scheduler le applica tutte. Il registro dice solo quanti dati sono stati
tolti, mai di chi.
"""

import datetime
import logging
from collections.abc import Callable
from dataclasses import dataclass

from axes.models import AccessLog
from django.utils import timezone

from .log import elimina_log_vecchi
from .models import RegistroConservazione

log = logging.getLogger("timone.conservazione")


@dataclass(frozen=True)
class Regola:
    dati: str  # che cosa scade, come si legge nella pagina
    tempo: str
    applica: Callable[[], int]  # ripetibile; restituisce quanti ne ha tolti


_REGOLE: dict[str, Regola] = {}
_ultimo_giro: datetime.date | None = None


def registra_regola(regola: Regola) -> None:
    _REGOLE[regola.dati] = regola


def regole() -> list[Regola]:
    return sorted(_REGOLE.values(), key=lambda r: r.dati)


def un_anno_fa() -> datetime.datetime:
    """Dodici mesi, per eccesso negli anni non bisestili: mai prima del termine."""
    return timezone.now() - datetime.timedelta(days=366)


def togli_accessi_vecchi() -> int:
    limite = un_anno_fa()
    quanti: int = AccessLog.objects.filter(attempt_time__lt=limite).delete()[0]
    return quanti + elimina_log_vecchi(limite)


def applica_tutte() -> None:
    for regola in regole():
        try:
            quanti = regola.applica()
        except Exception as errore:  # una regola che fallisce non ferma le altre
            # Solo il tipo: il messaggio può contenere dati personali
            log.error("Conservazione, «%s» non riuscita: %s", regola.dati, type(errore).__name__)
            continue
        if quanti:
            RegistroConservazione.objects.create(dati=regola.dati, quanti=quanti)


def giro_quotidiano() -> None:
    """Il lavoro dello scheduler. Dopo un riavvio rifà il giro del giorno, senza effetti."""
    global _ultimo_giro
    oggi = timezone.localdate()
    if _ultimo_giro != oggi:
        applica_tutte()
        _ultimo_giro = oggi
