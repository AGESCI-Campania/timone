"""Impostazioni del modulo: l'IBAN della Regione (D-44) resta cifrato, lo storico non lo riporta."""

from typing import Any

from django.db import transaction

from timone.core.cifratura import ValoreIllegibile, cifra, decifra
from timone.core.storico import registra

from .models import ImpostazioniEventi
from .services import _solo_segreteria


def iban_regione() -> str:
    """Vuoto se manca o se non si decifra più: in quel caso va reinserito."""
    try:
        return decifra(ImpostazioniEventi.correnti().iban_regione_cifrato)
    except ValoreIllegibile:
        return ""


def _uguale(cifrato: str, iban: str) -> bool:
    try:
        return decifra(cifrato) == iban
    except ValoreIllegibile:  # chiave cambiata: il nuovo valore lo sostituisce
        return False


@transaction.atomic
def salva(
    *,
    intestatario: str,
    url_buonacaccia: str,
    iban: str = "",
    togli_iban: bool = False,
    utente: Any,
) -> None:
    _solo_segreteria(utente)
    ImpostazioniEventi.correnti()
    riga = ImpostazioniEventi.objects.select_for_update().get(pk=1)
    if (riga.intestatario_regione, riga.url_buonacaccia) != (intestatario, url_buonacaccia):
        riga.intestatario_regione, riga.url_buonacaccia = intestatario, url_buonacaccia
        registra("eventi.impostazioni", riga, utente=utente)
    if iban and not _uguale(riga.iban_regione_cifrato, iban):
        riga.iban_regione_cifrato = cifra(iban)
        registra("eventi.iban_regione_cambiato", riga, utente=utente)
    elif togli_iban and not iban and riga.iban_regione_cifrato:
        riga.iban_regione_cifrato = ""
        registra("eventi.iban_regione_tolto", riga, utente=utente)
    riga.save()
