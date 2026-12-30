"""Le cose da fare nella pagina iniziale: ogni modulo registra la propria funzione in `ready()`.

    cose_da_fare.registra(lambda utente: [CosaDaFare("Note da verificare", url, quante)])

La funzione controlla da sé i permessi e restituisce solo ciò che riguarda quell'utente.
"""

import logging
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

log = logging.getLogger("timone.home")


@dataclass(frozen=True)
class CosaDaFare:
    etichetta: str
    url: str
    numero: int | None = None
    urgente: bool = False


FONTI: list[Callable[[Any], Iterable[CosaDaFare]]] = []


def registra(fonte: Callable[[Any], Iterable[CosaDaFare]]) -> None:
    if fonte not in FONTI:
        FONTI.append(fonte)


def per(utente: Any) -> list[CosaDaFare]:
    """Prima le urgenti. Una fonte che fallisce non blocca la pagina iniziale."""
    cose: list[CosaDaFare] = []
    for fonte in FONTI:
        try:
            cose += fonte(utente)
        except Exception:
            log.exception("Cose da fare non lette da %s", getattr(fonte, "__module__", "?"))
    return sorted(cose, key=lambda c: not c.urgente)
