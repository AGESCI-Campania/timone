"""L'unico modulo dei permessi (§ 8): chi può fare che cosa.

Le view e i menù chiamano queste funzioni, mai i ruoli direttamente. La visibilità dei singoli
oggetti sta in una sola funzione per oggetto (`visibili(utente)`) nel modulo che lo possiede, che
usa queste. Un permesso nuovo non specificato va solo all'amministratore.
"""

from collections.abc import Callable
from functools import wraps
from typing import Any

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import HttpRequest, HttpResponseBase

from .models import Ruolo

T = Ruolo.Tipo
GRUPPO_GESTIONE_ACCOUNT = "gestione-utenti"  # gruppo di Sestante (D-79)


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


def e_tecnico(utente: Any) -> bool:
    """Ruolo tecnico o amministratore (D-81): solo lo stato delle piattaforme e gli Aggiornamenti.

    Non vale entrando al posto di un altro: il ruolo è della persona.
    """
    return _ha(utente, T.ADMIN, T.TECNICO) and not getattr(utente, "utente_reale", None)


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


def gestisce_account(utente: Any) -> bool:
    """Vede gli account di Sestante (D-79): solo chi, all'ultimo accesso, era nel gruppo di Sestante.

    Nessun ruolo di Timone lo sostituisce, nemmeno l'amministratore o il superutente, e non vale
    entrando al posto di un altro. È il primo filtro: poi decide Sestante, a ogni lettura.
    """
    if (
        not (settings.SESTANTE_ACCOUNT_CLIENT_ID and settings.SESTANTE_ACCOUNT_CLIENT_SECRET)
        or not getattr(utente, "is_authenticated", False)
        or not utente.is_active
        or utente.is_superuser
        or getattr(utente, "utente_reale", None)
    ):
        return False
    if not hasattr(utente, "_gestisce_account"):
        from .adapters import SESTANTE, gruppi_ricevuti

        conto = utente.socialaccount_set.filter(provider=SESTANTE).first()
        utente._gestisce_account = bool(
            conto and GRUPPO_GESTIONE_ACCOUNT in gruppi_ricevuti(conto.extra_data)
        )
    return utente._gestisce_account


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


# --- Impersonificazione e gestione degli account (D-07) -----------------------------------


def chi_agisce(utente: Any) -> frozenset[int]:
    """Le chiavi dell'utente e di chi lo sta impersonando: i divieti su sé stessi valgono per tutti
    e due, o si aggirerebbero entrando al posto di un collega."""
    reale = getattr(utente, "utente_reale", None)
    return frozenset(u.pk for u in (utente, reale) if u is not None and u.pk)


def rango(utente: Any) -> int:
    """Chi autorizza le note sta sopra la segreteria, che le verifica: altrimenti la segreteria,
    entrando al posto di un Incaricato, farebbe da sola entrambi i passaggi. Lo stesso per chi ha il
    ruolo tecnico, che apre pagine chiuse alla segreteria."""
    if utente.is_superuser:
        return 5
    tipi = ruoli(utente)
    if T.ADMIN in tipi:
        return 4
    if tipi & {T.IRO, T.RR, T.TECNICO}:
        return 3
    return 2 if T.SEGRETERIA in tipi else 1


def puo_impersonare(attore: Any, bersaglio: Any) -> bool:
    """Segreteria e amministratori, verso rango uguale o inferiore; mai il superutente, sé stessi,
    chi è disattivato, né partendo da un'altra impersonificazione."""
    return bool(
        e_segreteria(attore)
        and not getattr(attore, "utente_reale", None)
        and bersaglio.is_active
        and not bersaglio.is_superuser
        and bersaglio.pk != attore.pk
        and rango(bersaglio) <= rango(attore)
    )


def controllo_hijack(*, hijacker: Any, hijacked: Any) -> bool:
    return puo_impersonare(hijacker, hijacked)


def puo_gestire(attore: Any, utente: Any) -> bool:
    """Modificare l'account di un'altra persona (attivazione, email, collegamento, invito)."""
    return bool(
        e_segreteria(attore)
        and not utente.is_superuser
        and utente.pk not in chi_agisce(attore)
        and rango(utente) <= max(rango(attore), 3)
    )
