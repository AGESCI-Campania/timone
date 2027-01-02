"""Confronto fra versioni scritte in modi diversi: `v1.3.3`, `3.0.0a11`, `3.0.0-alpha.11`."""

import re

_VERSIONE = re.compile(
    r"v?(\d+(?:\.\d+){0,4})(?:[-.]?(a|alpha|b|beta|rc)[-.]?(\d+))?", re.IGNORECASE
)
_FINALE = 9

Chiave = tuple[tuple[int, ...], int, int]


def chiave(versione: object) -> Chiave | None:
    """Valore ordinabile, None se non si capisce. Una versione preliminare viene prima della finale."""
    trovata = _VERSIONE.fullmatch(versione.strip()) if isinstance(versione, str) else None
    if trovata is None:
        return None
    numeri = tuple(int(n) for n in trovata[1].split("."))
    while len(numeri) > 1 and numeri[-1] == 0:  # 2.5 e 2.5.0 sono la stessa
        numeri = numeri[:-1]
    if not trovata[2]:
        return numeri, _FINALE, 0
    return numeri, {"a": 0, "b": 1, "r": 2}[trovata[2][0].lower()], int(trovata[3])


def piu_recente(nuova: object, attuale: object) -> bool | None:
    """None se una delle due non si capisce: mai dire «aggiornato» per sbaglio."""
    a, b = chiave(nuova), chiave(attuale)
    return None if a is None or b is None else a > b


def stabile(versione: object) -> bool:
    trovata = chiave(versione)
    return trovata is not None and trovata[1] == _FINALE
