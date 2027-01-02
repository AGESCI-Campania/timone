"""Pagina «Impostazioni»: una sezione per argomento, registrata dai moduli con `registra_pannello`.

Le sezioni brevi si compilano e si salvano nella pagina (`modulo` e `salva`); le altre mostrano lo
stato e portano alla propria pagina.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from django.forms import BaseForm
from django.http import HttpRequest
from django.utils.functional import SimpleLazyObject
from django.utils.text import slugify

from .aggiornamenti import versione_in_uso
from .models import Impostazioni


@dataclass(frozen=True)
class Stato:
    """L'etichetta accanto al titolo. `tono`: success a posto, warning da completare, secondary il resto."""

    testo: str
    tono: str = "secondary"


@dataclass(frozen=True)
class Pannello:
    titolo: str
    descrizione: str
    url_name: str  # la pagina propria; per le sezioni che si compilano qui, questa
    visibile: Callable[[Any], bool]
    ordine: int = 100
    stato: Callable[[], Stato] | None = None
    modulo: Callable[[Any], BaseForm] | None = None  # riceve i dati inviati, oppure None
    salva: Callable[[Any, Any], None] | None = None  # riceve il modulo valido e l'utente
    template: str = ""  # contenuto in più, con ciò che restituisce `contesto`
    contesto: Callable[[], dict[str, Any]] | None = None
    apribile: Callable[[Any], bool] | None = None  # chi vede il pulsante «Apri»: di base, tutti
    guida: str = ""  # riferimento di core/guide.py

    @property
    def codice(self) -> str:
        return slugify(self.titolo)


_PANNELLI: dict[str, Pannello] = {}


def registra_pannello(pannello: Pannello) -> None:
    _PANNELLI[pannello.codice] = pannello


def pannelli(utente: Any) -> list[Pannello]:
    return sorted(
        (p for p in _PANNELLI.values() if p.visibile(utente)), key=lambda p: (p.ordine, p.titolo)
    )


def contatti(request: HttpRequest) -> dict[str, Any]:
    """Context processor: l'indirizzo della segreteria nel piè di pagina, letto solo se serve."""
    return {"email_segreteria": SimpleLazyObject(lambda: Impostazioni.corrente().email_segreteria)}


def versione(request: HttpRequest) -> dict[str, Any]:
    """Context processor: la versione con cui è stata creata la pagina (D-80)."""
    return {"versione_in_uso": versione_in_uso}


def contesto(request: HttpRequest) -> dict[str, Any]:
    """Context processor: chi sta agendo davvero, durante un'impersonificazione, e i ruoli globali che
    tornano a valere ripassando da Sestante (D-82)."""
    return {
        "utente_reale": getattr(getattr(request, "user", None), "utente_reale", None),
        "conferma_ruoli": SimpleLazyObject(lambda: conferma_ruoli(request)),
    }


def conferma_ruoli(request: HttpRequest) -> dict[str, Any]:
    """Ruoli da confermare e indirizzo per farlo; vuoto se non serve o senza Sestante."""
    from timone.accounts.permessi import da_confermare
    from timone.accounts.views import collegamento_sestante

    ruoli = da_confermare(getattr(request, "user", None))
    pagina = request.get_full_path() if request.method == "GET" else "/"
    if not ruoli or not (indirizzo := collegamento_sestante(request, pagina)):
        return {}
    return {"ruoli": ", ".join(r.get_tipo_display() for r in ruoli), "indirizzo": indirizzo}
