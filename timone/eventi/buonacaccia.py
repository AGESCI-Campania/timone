"""Codice e link di BuonaCaccia: si ricavano l'uno dall'altro (D-41, V-23)."""

import re
from urllib.parse import parse_qsl, urlsplit

DOMINI = {"buonacaccia.net", "buonacaccia.agesci.it"}


def _dominio(host: str | None) -> str:
    return (host or "").lower().removeprefix("www.")


def codice_valido(codice: str) -> bool:
    return bool(re.fullmatch(r"[0-9]{1,20}", codice))


def codice_dal_link(indirizzo: str) -> str:
    """Il codice dell'evento, senza distinzione di maiuscole. ValueError se il link non è valido."""
    indirizzo = indirizzo.strip()
    if "://" not in indirizzo:
        indirizzo = f"https://{indirizzo}"
    parti = urlsplit(indirizzo)
    codici = [v.strip() for k, v in parse_qsl(parti.query) if k.lower() == "e"]
    if (
        parti.scheme.lower() not in ("http", "https")
        or _dominio(parti.hostname) not in DOMINI
        or parti.path.lower() != "/event.aspx"
        or len(codici) != 1
        or not codice_valido(codici[0])
    ):
        raise ValueError("Il link non è quello di un evento su BuonaCaccia.")
    return codici[0]


def concilia(codice: str, indirizzo: str) -> str:
    """Il codice, dal codice o dal link; ValueError se non sono validi o non coincidono."""
    codice = codice.strip()
    if codice and not codice_valido(codice):
        raise ValueError("Il codice BuonaCaccia è formato da sole cifre.")
    if not indirizzo.strip():
        return codice
    dal_link = codice_dal_link(indirizzo)
    if codice and codice != dal_link:
        raise ValueError("Il codice e il link di BuonaCaccia indicano due eventi diversi.")
    return dal_link


def link(codice: str) -> str:
    from .models import ImpostazioniEventi

    return f"{ImpostazioniEventi.correnti().url_buonacaccia}{codice}"
