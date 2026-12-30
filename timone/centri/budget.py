"""Speso, impegnato e residuo (D-24). Gli importi arrivano dagli altri moduli.

Ogni modulo che spende aggiunge in `ready()` una funzione `(centri, anno) -> {centro_id: centesimi}`
a FONTI_SPESO o a FONTI_IMPEGNATO: questo modulo non conosce note spese né anticipi.
"""

from collections import Counter
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass

from .models import Budget

Fonte = Callable[[Collection[int], int], Mapping[int, int]]

FONTI_SPESO: list[Fonte] = []
FONTI_IMPEGNATO: list[Fonte] = []


@dataclass(frozen=True)
class Situazione:
    budget: int | None  # None = non indicato
    speso_prima: int
    speso: int  # compreso speso_prima
    impegnato: int

    @property
    def residuo(self) -> int | None:
        return None if self.budget is None else self.budget - self.speso

    @property
    def residuo_indicativo(self) -> int | None:
        """Toglie anche l'impegnato: può ancora cambiare."""
        return None if self.budget is None else self.budget - self.speso - self.impegnato

    @property
    def sforato(self) -> bool:
        return self.residuo is not None and self.residuo < 0

    @property
    def a_rischio(self) -> bool:
        """Non ancora sforato, ma lo sarà se si paga tutto l'impegnato."""
        indicativo = self.residuo_indicativo
        return not self.sforato and indicativo is not None and indicativo < 0


def _somma(fonti: list[Fonte], centri: Collection[int], anno: int) -> Counter[int]:
    totale: Counter[int] = Counter()
    for fonte in fonti:
        totale.update(fonte(centri, anno))
    return totale


def situazioni(centri: Collection[int], anno: int) -> dict[int, Situazione]:
    """Un centro alla volta, senza sommare i figli."""
    budget = {b.centro_id: b for b in Budget.objects.filter(centro__in=centri, anno=anno)}
    speso = _somma(FONTI_SPESO, centri, anno)
    impegnato = _somma(FONTI_IMPEGNATO, centri, anno)
    risultato = {}
    for pk in centri:
        riga = budget.get(pk)
        prima = riga.speso_prima if riga else 0
        risultato[pk] = Situazione(
            budget=riga.importo if riga else None,
            speso_prima=prima,
            speso=prima + speso[pk],
            impegnato=impegnato[pk],
        )
    return risultato


def situazione(centro_id: int, anno: int) -> Situazione:
    return situazioni([centro_id], anno)[centro_id]
