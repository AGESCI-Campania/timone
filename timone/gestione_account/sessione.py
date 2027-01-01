"""Il token di Sestante sta cifrato nella sessione sul server, mai nel browser né nei log."""

import contextlib
import time
from typing import Any

from django.contrib.auth.signals import user_logged_out
from django.dispatch import receiver

from timone.core.cifratura import ValoreIllegibile, cifra, decifra

from . import sestante

CHIAVE = "account_sestante"
DURATA_MASSIMA = 15 * 60


def apri(request: Any, token: str, durata: int) -> None:
    request.session[CHIAVE] = {
        "token": cifra(token),
        "fine": int(time.time()) + min(durata, DURATA_MASSIMA),
        "utente": request.user.pk,
    }


def token(request: Any) -> str:
    """Il token ancora valido; solleva `AccessoScaduto` se non c'è."""
    dati = request.session.get(CHIAVE)
    try:
        if dati and dati["fine"] > time.time() and dati["utente"] == request.user.pk:
            return decifra(dati["token"])
    except ValoreIllegibile:
        pass
    if dati:
        request.session.pop(CHIAVE, None)
    raise sestante.AccessoScaduto


def chiudi(request: Any) -> None:
    """Toglie il token dalla sessione e lo revoca su Sestante."""
    dati = request.session.pop(CHIAVE, None)
    if dati and dati["fine"] > time.time():
        with contextlib.suppress(ValoreIllegibile):
            sestante.revoca(decifra(dati["token"]))


@receiver(user_logged_out)
def _all_uscita(request: Any, **kwargs: Any) -> None:
    if request is not None and hasattr(request, "session"):
        chiudi(request)
