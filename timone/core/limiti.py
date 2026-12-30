"""Limiti sui tentativi per le pagine che non passano da django-axes (D-65)."""

import hashlib
import time

from django.core.cache import cache


def consenti(azione: str, chiave: object, *, massimo: int, secondi: int) -> bool:
    """Conta un tentativo; False se nella finestra ce ne sono già `massimo`.

    La chiave finisce in cache solo come impronta: può contenere indirizzi IP o email.
    """
    impronta = hashlib.sha256(f"{azione}|{chiave}".encode()).hexdigest()
    voce = f"limite:{impronta}"
    adesso = time.time()
    quanti, fine = cache.get(voce) or (0, adesso + secondi)
    if fine <= adesso:
        quanti, fine = 0, adesso + secondi
    if quanti >= massimo:
        return False
    cache.set(voce, (quanti + 1, fine), timeout=int(fine - adesso) + 1)
    return True
