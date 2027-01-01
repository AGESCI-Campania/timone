"""Pagina «Impostazioni»: i moduli vi aggiungono le proprie con `registra_pannello`."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from django.http import HttpRequest
from django.utils.functional import SimpleLazyObject

from .models import Impostazioni


@dataclass(frozen=True)
class Pannello:
    titolo: str
    descrizione: str
    url_name: str
    visibile: Callable[[Any], bool]
    ordine: int = 100


_PANNELLI: dict[str, Pannello] = {}


def registra_pannello(pannello: Pannello) -> None:
    _PANNELLI[pannello.url_name] = pannello


def pannelli(utente: Any) -> list[Pannello]:
    return sorted(
        (p for p in _PANNELLI.values() if p.visibile(utente)), key=lambda p: (p.ordine, p.titolo)
    )


def contatti(request: HttpRequest) -> dict[str, Any]:
    """Context processor: l'indirizzo della segreteria nel piè di pagina, letto solo se serve."""
    return {"email_segreteria": SimpleLazyObject(lambda: Impostazioni.corrente().email_segreteria)}


def contesto(request: HttpRequest) -> dict[str, Any]:
    """Context processor: chi sta agendo davvero, durante un'impersonificazione."""
    return {"utente_reale": getattr(getattr(request, "user", None), "utente_reale", None)}
