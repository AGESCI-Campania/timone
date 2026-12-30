"""Menù principale (D-02): una voce di primo livello per modulo, con le funzioni sotto.

Ogni modulo registra la propria sezione nel metodo `ready()` del suo AppConfig. Le voci si vedono
solo se `visibile(utente)` è vero, con le funzioni di `timone.accounts.permessi`.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from django.http import HttpRequest


@dataclass(frozen=True)
class Voce:
    etichetta: str
    url_name: str
    visibile: Callable[[Any], bool]


@dataclass(frozen=True)
class Sezione:
    etichetta: str
    url_name: str  # pagina di atterraggio del modulo
    visibile: Callable[[Any], bool]
    ordine: int
    voci: tuple[Voce, ...] = field(default_factory=tuple)


_SEZIONI: dict[str, Sezione] = {}


def registra_sezione(sezione: Sezione) -> None:
    _SEZIONI[sezione.url_name] = sezione


def menu(request: HttpRequest) -> dict[str, Any]:
    """Context processor: `menu_sezioni` = [(sezione, voci visibili)]."""
    utente = getattr(request, "user", None)
    if utente is None or not utente.is_authenticated:
        return {"menu_sezioni": []}
    return {
        "menu_sezioni": [
            (s, [v for v in s.voci if v.visibile(utente)])
            for s in sorted(_SEZIONI.values(), key=lambda s: s.ordine)
            if s.visibile(utente)
        ]
    }
