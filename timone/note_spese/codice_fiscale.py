"""Forma e carattere di controllo del codice fiscale di una persona (D.M. 23/12/1976), omocodie comprese."""

import re

from django.core.exceptions import ValidationError

_CIFRA = "[0-9LMNPQRSTUV]"  # le omocodie sostituiscono le cifre con queste lettere
_FORMA = re.compile(rf"[A-Z]{{6}}{_CIFRA}{{2}}[A-EHLMPRST]{_CIFRA}{{2}}[A-Z]{_CIFRA}{{3}}[A-Z]")
_DISPARI = (1, 0, 5, 7, 9, 13, 15, 17, 19, 21, 2, 4, 18, 20, 11, 3, 6, 8, 12, 14, 16, 10, 22, 25, 24, 23)  # fmt: skip


def _valore(carattere: str) -> int:
    return int(carattere) if carattere.isdigit() else ord(carattere) - ord("A")


def controllo(primi_quindici: str) -> str:
    somma = sum(
        _valore(c) if posto % 2 else _DISPARI[_valore(c)] for posto, c in enumerate(primi_quindici)
    )
    return chr(ord("A") + somma % 26)


def normalizza(testo: str) -> str:
    codice = "".join(testo.split()).upper()
    if not _FORMA.fullmatch(codice) or controllo(codice[:15]) != codice[15]:
        raise ValidationError(
            "Il codice fiscale non è corretto: controllalo sulla tessera sanitaria."
        )
    return codice


def mascherato(codice: str) -> str:
    return f"{codice[:3]}•••••••••{codice[-1]}" if codice else ""
