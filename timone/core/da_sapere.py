"""«Da sapere» (D-80): le novità che chiedono di fare qualcosa, mostrate una volta per persona.

Si decidono a ogni release e si scrivono qui; testo e destinatari li approva Andrea. Un messaggio
pubblicato non si modifica e il suo codice non si riusa; quando non serve più si toglie.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Any

from django.utils import timezone

from timone.accounts.permessi import e_amministratore, e_segreteria

from .models import MessaggioLetto


@dataclass(frozen=True)
class Messaggio:
    codice: str
    dal: date  # giorno della release: chi entra per la prima volta dopo non lo vede
    titolo: str
    testo: str
    per: Callable[[Any], bool]  # una funzione di accounts.permessi
    url_name: str = ""
    collegamento: str = ""


MESSAGGI: tuple[Messaggio, ...] = (
    Messaggio(
        "impostazioni-una-pagina",
        date(2027, 1, 1),
        "Le impostazioni ora sono in una pagina sola",
        "Controlla che ci sia l'email della segreteria: compare in fondo a ogni pagina.",
        e_segreteria,
        "core:impostazioni",
        "Apri le impostazioni",
    ),
    Messaggio(
        "stato-piattaforme",
        date(2027, 1, 2),
        "Ora vedi lo stato di tutte le piattaforme",
        "Per attivarlo serve un comando sul server: è nel registro dell'aggiornamento.",
        e_amministratore,
        "piattaforme:quadro",
        "Apri «Piattaforme»",
    ),
)


def per(utente: Any) -> list[Messaggio]:
    """Quelli ancora da leggere, dal più vecchio."""
    iscritto = timezone.localdate(utente.date_joined)
    suoi = [m for m in MESSAGGI if iscritto <= m.dal and m.per(utente)]
    if not suoi:
        return []
    letti = set(MessaggioLetto.objects.filter(utente=utente).values_list("codice", flat=True))
    return sorted((m for m in suoi if m.codice not in letti), key=lambda m: m.dal)


def segna_letto(utente: Any, codice: str) -> bool:
    """Falso se il messaggio non c'è o non è per lui."""
    if codice not in {m.codice for m in per(utente)}:
        return False
    MessaggioLetto.objects.get_or_create(utente=utente, codice=codice)
    return True
