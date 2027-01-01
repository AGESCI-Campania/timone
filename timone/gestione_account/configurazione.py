"""Piattaforme che comunicano i ruoli locali (D-79): un elenco in `.env`, nessun codice per ognuna."""

from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

from django.conf import settings

TOKEN_MINIMO = 32


@dataclass(frozen=True)
class Piattaforma:
    codice: str  # slug su Sestante
    nome: str
    indirizzo: str
    token: str = field(repr=False)

    @property
    def problema(self) -> str:
        """Perché non si può interrogare; vuoto se è a posto. Senza https il token non parte."""
        parti = urlsplit(self.indirizzo)
        if parti.scheme != "https" or not parti.hostname or parti.username or parti.query:
            return "indirizzo https mancante o non valido"
        if len(self.token) < TOKEN_MINIMO:
            return f"token assente o più corto di {TOKEN_MINIMO} caratteri"
        return ""


def piattaforme() -> list[Piattaforma]:
    return [Piattaforma(**dati) for dati in settings.RUOLI_PIATTAFORME]


def piattaforma(codice: str) -> Piattaforma | None:
    return next((p for p in piattaforme() if p.codice == codice), None)


def controlla(app_configs: Any, **kwargs: Any) -> list[Any]:
    """Avviso a ogni avvio: una configurazione incompleta non ferma Timone."""
    from django.core.checks import Warning

    return [
        Warning(f"Ruoli di «{p.codice}»: {p.problema}.", id="gestione_account.W001")
        for p in piattaforme()
        if p.problema
    ]
