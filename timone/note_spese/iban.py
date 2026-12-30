"""Controllo e mascheratura dell'IBAN (D-22). Nessun messaggio contiene mai il valore."""

import re
import unicodedata

from django.core.exceptions import ValidationError

# Lunghezza per Paese (registro IBAN, ISO 13616), ripresa da segreteria-hirpinia
_LUNGHEZZE = {
    voce[:2]: int(voce[2:])
    for voce in [
        "AD24",
        "AE23",
        "AL28",
        "AT20",
        "AZ28",
        "BA20",
        "BE16",
        "BG22",
        "BH22",
        "BR29",
        "BY28",
        "CH21",
        "CR22",
        "CY28",
        "CZ24",
        "DE22",
        "DK18",
        "DO28",
        "EE20",
        "EG29",
        "ES24",
        "FI18",
        "FO18",
        "FR27",
        "GB22",
        "GE22",
        "GI23",
        "GL18",
        "GR27",
        "GT28",
        "HR21",
        "HU28",
        "IE22",
        "IL23",
        "IQ23",
        "IS26",
        "IT27",
        "JO30",
        "KW30",
        "KZ20",
        "LB28",
        "LC32",
        "LI21",
        "LT20",
        "LU20",
        "LV21",
        "LY25",
        "MC27",
        "MD24",
        "ME22",
        "MK19",
        "MR27",
        "MT31",
        "MU30",
        "NL18",
        "NO15",
        "PK24",
        "PL28",
        "PS29",
        "PT25",
        "QA29",
        "RO24",
        "RS22",
        "SA24",
        "SC31",
        "SE24",
        "SI19",
        "SK24",
        "SM27",
        "ST25",
        "SV28",
        "TL23",
        "TN24",
        "TR26",
        "UA29",
        "VA22",
        "VG24",
        "XK20",
    ]
}


def normalizza(valore: str) -> str:
    """Toglie spazi e trattini, mette in maiuscolo. Restituisce l'IBAN valido o ValidationError."""
    iban = re.sub(r"[\s-]", "", valore).upper()
    lunghezza = _LUNGHEZZE.get(iban[:2])
    if lunghezza is None or not re.fullmatch(r"[A-Z]{2}[0-9]{2}[A-Z0-9]+", iban):
        raise ValidationError(
            "IBAN non valido: deve iniziare con la sigla del Paese, per esempio IT."
        )
    if len(iban) != lunghezza:
        raise ValidationError(f"IBAN non valido: per questo Paese servono {lunghezza} caratteri.")
    cifre = "".join(str(int(c, 36)) for c in iban[4:] + iban[:4])
    if int(cifre) % 97 != 1:
        raise ValidationError("IBAN non valido: controlla di averlo scritto bene.")
    return iban


def maschera(iban: str) -> str:
    """«IT•• •••• 4521»: Paese e ultime quattro cifre."""
    return f"{iban[:2]}•• •••• {iban[-4:]}" if len(iban) > 6 else ""


def parole(nome: str) -> frozenset[str]:
    """Le parole di un nome, senza accenti né maiuscole, per confrontare intestatario e beneficiario."""
    piano = unicodedata.normalize("NFKD", nome).encode("ascii", "ignore").decode().lower()
    return frozenset(re.findall(r"[a-z0-9]+", piano))
