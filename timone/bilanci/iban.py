"""Controllo formale dell'IBAN. Il valore non compare mai nei messaggi d'errore."""

import re


def normalizza(testo: str) -> str:
    """Senza spazi e maiuscolo; ValueError se lunghezza o cifre di controllo non tornano."""
    iban = re.sub(r"\s", "", testo).upper()
    valido = bool(re.fullmatch(r"[A-Z]{2}[0-9]{2}[A-Z0-9]{11,30}", iban))
    if valido and iban.startswith("IT"):
        valido = bool(re.fullmatch(r"IT[0-9]{2}[A-Z][0-9]{10}[A-Z0-9]{12}", iban))
    if valido:
        cifre = "".join(str(int(c, 36)) for c in iban[4:] + iban[:4])
        valido = int(cifre) % 97 == 1
    if not valido:
        raise ValueError("L'IBAN non è valido: controlla di averlo scritto per intero.")
    return iban


def a_gruppi(iban: str) -> str:
    return " ".join(iban[i : i + 4] for i in range(0, len(iban), 4))
