"""L'unico modulo dei permessi (§ 8): chi può fare che cosa.

Le view e i menù chiamano queste funzioni, mai i ruoli direttamente. La visibilità dei singoli
oggetti sta in una sola funzione per oggetto (`visibili(utente)`) nel modulo che lo possiede, che
usa queste. Un permesso nuovo non specificato va solo all'amministratore.
"""

from collections.abc import Callable
from functools import wraps
from typing import Any

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import HttpRequest, HttpResponseBase

from .models import Ruolo

T = Ruolo.Tipo


def ruoli(utente: Any) -> frozenset[str]:
    """Tipi di ruolo attivi oggi. Letti una volta per richiesta (l'utente è nuovo ogni volta)."""
    if not getattr(utente, "is_authenticated", False) or not utente.is_active:
        return frozenset()
    if not hasattr(utente, "_ruoli_attivi"):
        utente._ruoli_attivi = frozenset(utente.ruoli.attivi().values_list("tipo", flat=True))
    return utente._ruoli_attivi


def _ha(utente: Any, *tipi: str) -> bool:
    # Il superutente di emergenza può tutto, senza avere il ruolo di amministratore
    if getattr(utente, "is_superuser", False) and utente.is_active:
        return True
    return bool(ruoli(utente) & set(tipi))


def e_amministratore(utente: Any) -> bool:
    return _ha(utente, T.ADMIN)


def e_segreteria(utente: Any) -> bool:
    """Segreteria o amministratore: anagrafica, struttura, incarichi, accessi, ruoli locali."""
    return _ha(utente, T.ADMIN, T.SEGRETERIA)


def e_iro(utente: Any) -> bool:
    return T.IRO in ruoli(utente)


def e_rr(utente: Any) -> bool:
    return T.RR in ruoli(utente)


def e_redazione(utente: Any) -> bool:
    return T.REDAZIONE_NEWSLETTER in ruoli(utente)


def e_capo(utente: Any) -> bool:
    """Chi è collegato a un capo ha i permessi della riga «Capo», qualunque altro ruolo abbia."""
    return bool(getattr(utente, "is_authenticated", False) and utente.is_active and utente.capo_id)


def centri_incaricato(utente: Any) -> frozenset[int]:
    """Centri di costo di cui l'utente è incaricato (senza i figli: nessuna somma, D-24)."""
    if not getattr(utente, "is_authenticated", False):
        return frozenset()
    return frozenset(
        utente.ruoli.attivi().filter(tipo=T.INCARICATO_CDC).values_list("centro_id", flat=True)
    )


def richiede(regola: Callable[[Any], bool]) -> Callable:
    """Decoratore per le view: accesso obbligatorio e regola vera, altrimenti 403."""

    def decoratore(view: Callable[..., HttpResponseBase]) -> Callable[..., HttpResponseBase]:
        @login_required
        @wraps(view)
        def controllata(request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponseBase:
            if not regola(request.user):
                raise PermissionDenied
            return view(request, *args, **kwargs)

        return controllata

    return decoratore
