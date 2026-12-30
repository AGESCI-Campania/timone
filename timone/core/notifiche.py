"""Avvisi di servizio (D-16): un solo punto d'ingresso per tutti i moduli.

Partono dopo la conferma della transazione; un avviso fallito non blocca mai l'operazione.
I canali (email e push, `core.canali`) si registrano in CANALI all'avvio.
"""

import logging
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from django.db import transaction

log = logging.getLogger("timone.notifiche")


@dataclass(frozen=True)
class Avviso:
    """`url` è un percorso interno. `modello` è il codice del testo email modificabile (D-75),
    registrato con `core.testi.registra_modello`; `valori` riempie le sue variabili ({nome} c'è
    sempre). Senza modello parte l'email generica con titolo e testo. Titolo e testo vanno anche nella notifica push, che si legge a schermo bloccato: niente dati riservati."""

    titolo: str
    testo: str
    url: str = ""
    modello: str = ""
    valori: Mapping[str, object] = field(default_factory=dict, hash=False)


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
