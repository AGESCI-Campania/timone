"""Il file scritto ogni ora sul server da `scripts/stato-piattaforme.sh` (D-81). Timone lo legge soltanto."""

import datetime
import json
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from django.conf import settings
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from .confronto import chiave
from .elenco import APPLICATIVI

log = logging.getLogger("timone.piattaforme")

FORMATO = 1
FRESCO = datetime.timedelta(hours=24)
MASSIMO = 1024 * 1024
_COMMIT = re.compile(r"[0-9a-f]{40}")


@dataclass(frozen=True)
class Installata:
    versione: str = ""
    commit: str = ""
    commit_del: datetime.datetime | None = None
    tema: str = ""
    applicativi: dict[str, str] | None = None  # None: i container non si leggono
    backup_del: datetime.datetime | None = None
    backup_byte: int = 0
    errori: tuple[str, ...] = ()


@dataclass(frozen=True)
class Lettura:
    letta_il: datetime.datetime | None = None
    piattaforme: dict[str, Installata] = field(default_factory=dict)

    @property
    def fresca(self) -> bool:
        return self.letta_il is not None and timezone.now() - self.letta_il <= FRESCO


RICHIESTA = "leggi-stato"
INSTALLATA = "lettura-installata"


def puo_chiedere() -> bool:
    """Sul server c'è l'unità che avvia la lettura quando Timone la chiede."""
    return (Path(settings.AGGIORNAMENTI_DIR) / INSTALLATA).exists()


def chiedi_lettura() -> bool:
    """Crea un file vuoto: il server guarda solo se c'è, lo toglie e rilegge le piattaforme."""
    if not puo_chiedere():
        return False
    try:
        (Path(settings.AGGIORNAMENTI_DIR) / RICHIESTA).touch()
    except OSError as errore:
        log.error("Lettura del server non richiesta: %s", errore.strerror)
        return False
    return True


def _data(valore: Any) -> datetime.datetime | None:
    try:
        data = parse_datetime(valore) if isinstance(valore, str) else None
    except ValueError:
        return None
    return data if data is not None and timezone.is_aware(data) else None


def _versione(valore: Any) -> str:
    return valore if isinstance(valore, str) and len(valore) <= 40 and chiave(valore) else ""


def _installata(dati: Any) -> Installata:
    if not isinstance(dati, dict):
        return Installata()
    backup = dati.get("backup")
    backup = backup if isinstance(backup, dict) else {}
    grezzi, commit, byte = dati.get("applicativi"), dati.get("commit"), backup.get("byte")
    applicativi = None
    if isinstance(grezzi, dict):
        applicativi = {c: v for c in APPLICATIVI if (v := _versione(grezzi.get(c)))}
    errori = dati.get("errori")
    return Installata(
        versione=_versione(dati.get("versione")),
        commit=commit if isinstance(commit, str) and _COMMIT.fullmatch(commit) else "",
        commit_del=_data(dati.get("commit_del")),
        tema=_versione(dati.get("tema")),
        applicativi=applicativi,
        backup_del=_data(backup.get("quando")),
        backup_byte=byte if isinstance(byte, int) and byte > 0 else 0,
        errori=tuple(str(e)[:200] for e in errori[:10]) if isinstance(errori, list) else (),
    )


def leggi() -> Lettura:
    """Non solleva: senza file, o con un file rovinato, tutto risulta «non disponibile»."""
    try:
        with open(settings.STATO_PIATTAFORME_FILE, "rb") as f:
            dati = json.loads(f.read(MASSIMO))
        if dati["formato"] != FORMATO or not isinstance(dati["piattaforme"], dict):
            raise ValueError
    except FileNotFoundError:
        return Lettura()
    except (OSError, ValueError, KeyError, TypeError) as errore:
        log.warning("Stato delle piattaforme non leggibile: %s", type(errore).__name__)
        return Lettura()
    return Lettura(
        _data(dati.get("letto_il")),
        {str(codice): _installata(voce) for codice, voce in dati["piattaforme"].items()},
    )
