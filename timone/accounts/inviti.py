"""Dare l'accesso a un capo (D-65): contratto usato da eventi e deleghe.

La creazione dell'invito su Sestante arriva con F2; il contratto non cambia.
"""

from dataclasses import dataclass
from typing import Any

from django.db import transaction

from timone.anagrafica.models import Capo
from timone.core.storico import registra

from .models import User


class EmailGiaUsata(Exception):
    """L'email è dell'account di un altro capo: la segreteria deve indicarne un'altra."""


@dataclass(frozen=True)
class Accesso:
    utente: User
    nuovo: bool  # True = appena pre-registrato: serve l'invito


@transaction.atomic
def assicura_accesso(capo: Capo, email: str, *, richiesto_da: Any) -> Accesso:
    """L'account del capo; se non c'è lo pre-registra con quell'email. Un account che c'è non cambia."""
    esistente = User.objects.filter(capo=capo).first()
    if esistente:
        return Accesso(esistente, nuovo=False)
    email = User.objects.normalize_email(email)
    utente = User.objects.select_for_update().filter(email__iexact=email).first()
    if utente and (utente.capo_id or utente.is_superuser):
        raise EmailGiaUsata
    if utente is None:
        utente = User.objects.create_user(email)
    utente.capo = capo
    utente.first_name, utente.last_name = capo.nome[:150], capo.cognome[:150]
    utente.save()
    registra("accesso.preregistrato", utente, utente=richiesto_da, capo=capo.pk)
    return Accesso(utente, nuovo=True)
