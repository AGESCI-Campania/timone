"""Avvisi di servizio (D-16): un solo punto d'ingresso per tutti i moduli.

Partono dopo la conferma della transazione; un avviso fallito non blocca mai l'operazione.
Email e push si registrano in CANALI (fase F2); fino ad allora gli avvisi non escono.
"""

import logging
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from django.db import transaction

log = logging.getLogger("timone.notifiche")


@dataclass(frozen=True)
class Avviso:
    """`url` è un percorso interno. `modello` è il codice del testo email modificabile (D-75)."""

    titolo: str
    testo: str
    url: str = ""
    modello: str = ""


CANALI: list[Callable[[Any, Avviso], object]] = []


def _invia(utenti: list[Any], avviso: Avviso) -> None:
    for utente in utenti:
        for canale in CANALI:
            try:
                canale(utente, avviso)
            except Exception as errore:  # niente testo dell'errore: può contenere indirizzi
                log.error("Avviso non inviato (utente %s): %s", utente.pk, type(errore).__name__)


def avvisa(utenti: Iterable[Any], avviso: Avviso) -> None:
    destinatari = list({u.pk: u for u in utenti if u is not None and u.is_active}.values())
    if destinatari:
        transaction.on_commit(lambda: _invia(destinatari, avviso))
