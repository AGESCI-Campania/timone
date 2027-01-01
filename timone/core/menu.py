"""Menù laterale (D-02): una voce di primo livello per modulo, con le funzioni sotto.

Ogni modulo registra la propria sezione nel metodo `ready()` del suo AppConfig. Le voci si vedono
solo se `visibile(utente)` è vero, con le funzioni di `timone.accounts.permessi`. Le pagine che
riguardano il proprio account vanno nel menù dell'avatar, con `registra_personale`.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

from django.http import HttpRequest
from django.urls import Resolver404, resolve

ICONA = "grid"
MANUALE = "https://segreteriacampania.readthedocs.io/it/stable/"
# Pagine per tutti: il loro indirizzo somiglia a quello di una sezione, ma non ne fanno parte
FUORI_DAL_MENU = {"core:informativa", "accounts:conferma_email", "accounts:richiesta_accesso"}


@dataclass(frozen=True)
class Voce:
    etichetta: str
    url_name: str
    visibile: Callable[[Any], bool]
    icona: str = ""  # solo nel menù dell'avatar: un file di templates/icone, senza estensione
    ancora: str = ""


@dataclass(frozen=True)
class Sezione:
    etichetta: str
    url_name: str  # pagina di atterraggio del modulo
    visibile: Callable[[Any], bool]
    ordine: int
    voci: tuple[Voce, ...] = field(default_factory=tuple)
    icona: str = ICONA  # un file di templates/icone, senza estensione


_SEZIONI: dict[str, Sezione] = {}
_PERSONALI: list[tuple[int, Voce]] = []


def registra_sezione(sezione: Sezione) -> None:
    _SEZIONI[sezione.url_name] = sezione


def registra_personale(ordine: int, voce: Voce) -> None:
    _PERSONALI.append((ordine, voce))


def sezione_della_pagina(pagina: str, sezioni: list[tuple[Sezione, list[Voce]]]) -> str:
    """La sezione da aprire: quella con la voce, altrimenti quella del modulo della pagina."""
    if not pagina or pagina in FUORI_DAL_MENU or pagina in {v.url_name for _, v in _PERSONALI}:
        return ""
    modulo, separatore, _ = pagina.partition(":")
    prefisso = modulo + separatore
    for trovata in (
        lambda s, voci: s.url_name == pagina,
        lambda s, voci: any(v.url_name == pagina for v in voci),
        lambda s, voci: separatore and s.url_name.startswith(prefisso),
        lambda s, voci: separatore and any(v.url_name.startswith(prefisso) for v in voci),
    ):
        for sezione, voci in sezioni:
            if trovata(sezione, voci):
                return sezione.url_name
    return ""


def sezioni_visibili(utente: Any) -> list[tuple[Sezione, list[Voce]]]:
    return [
        (s, [v for v in s.voci if v.visibile(utente)])
        for s in sorted(_SEZIONI.values(), key=lambda s: s.ordine)
        if s.visibile(utente)
    ]


def icona_della_pagina(percorso: str) -> str:
    """L'icona del modulo a cui porta un indirizzo interno."""
    try:
        pagina = resolve(urlsplit(percorso).path).view_name
    except Resolver404:
        return ICONA
    tutte = [(s, list(s.voci)) for s in _SEZIONI.values()]
    sezione = _SEZIONI.get(sezione_della_pagina(pagina, tutte))
    return sezione.icona if sezione else ICONA


def menu(request: HttpRequest) -> dict[str, Any]:
    """Context processor: `menu_sezioni` = [(sezione, voci visibili)] e la posizione attuale."""
    utente = getattr(request, "user", None)
    if utente is None or not utente.is_authenticated:
        return {"menu_sezioni": [], "manuale_url": MANUALE}
    sezioni = sezioni_visibili(utente)
    pagina = request.resolver_match.view_name if request.resolver_match else ""
    return {
        "menu_sezioni": sezioni,
        "menu_pagina": pagina,
        "menu_aperta": sezione_della_pagina(pagina, sezioni),
        "menu_personale": [
            v for _, v in sorted(_PERSONALI, key=lambda p: p[0]) if v.visibile(utente)
        ],
        "manuale_url": MANUALE,
    }
