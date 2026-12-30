"""Punto di aggancio per il modulo delle note spese (D-43).

Il modulo aggiunge in ready() una funzione `(evento) -> centesimi` con il totale delle note liquidate
dell'evento. La segreteria lo vede accanto al bilancio, senza somme.
"""

from collections.abc import Callable

from timone.eventi.models import Evento

NOTE_LIQUIDATE: list[Callable[[Evento], int]] = []


def note_liquidate(evento: Evento) -> int | None:
    """None se nessun modulo fornisce il dato."""
    return sum(f(evento) for f in NOTE_LIQUIDATE) if NOTE_LIQUIDATE else None
