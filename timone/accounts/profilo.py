"""Preferenze personali: email per gli avvisi (D-67) e notifiche push (D-16)."""

import base64
import binascii
from typing import Any

from django.core import signing
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.urls import reverse

from timone.core import canali, posta
from timone.core.limiti import consenti
from timone.core.models import IscrizionePush
from timone.core.storico import registra

from .models import User

SALE = "timone.accounts.email_avvisi"
GIORNI = 3
DISPOSITIVI_MASSIMI = 10


@transaction.atomic
def cambia_email_avvisi(utente: User, email: str) -> bool:
    """True se è partita l'email di conferma. Vuota o uguale a quella di accesso = quella di accesso."""
    email = email.strip().lower()
    if email in ("", utente.email):
        utente.email_avvisi = utente.email_avvisi_in_attesa = ""
        utente.save(update_fields=["email_avvisi", "email_avvisi_in_attesa"])
        registra("profilo.email_avvisi", utente, utente=utente, descrizione="Email di accesso")
        return False
    validate_email(email)
    if not consenti("email_avvisi", utente.pk, massimo=5, secondi=3600):
        raise ValidationError("Troppe richieste: riprova fra un'ora.")
    utente.email_avvisi_in_attesa = email
    utente.save(update_fields=["email_avvisi_in_attesa"])
    gettone = signing.dumps([utente.pk, email], salt=SALE)
    link = posta.indirizzo_completo(reverse("accounts:conferma_email_avvisi", args=[gettone]))
    valori = {"nome": utente.first_name or utente.email, "link": link, "giorni": GIORNI}
    posta.invia_dopo_il_commit("conferma_email_avvisi", email, valori)
    return True


def _leggi(gettone: str) -> tuple[User, str]:
    try:
        pk, email = signing.loads(gettone, salt=SALE, max_age=GIORNI * 86400)
        utente = User.objects.get(pk=pk, email_avvisi_in_attesa=email, is_active=True)
    except signing.BadSignature, User.DoesNotExist, ValueError, TypeError:
        raise ValidationError("Il link è scaduto o è già stato usato.") from None
    return utente, email


def email_da_confermare(gettone: str) -> str:
    return _leggi(gettone)[1]


@transaction.atomic
def conferma_email_avvisi(gettone: str) -> None:
    utente, email = _leggi(gettone)
    utente.email_avvisi, utente.email_avvisi_in_attesa = email, ""
    utente.save(update_fields=["email_avvisi", "email_avvisi_in_attesa"])
    registra("profilo.email_avvisi", utente, utente=utente, descrizione="Confermata dal link")


def _chiave(valore: Any, lunghezza: int) -> str:
    try:
        testo = str(valore)
        if len(base64.urlsafe_b64decode(testo + "=" * (-len(testo) % 4))) != lunghezza:
            raise ValueError
    except binascii.Error, ValueError:
        raise ValidationError("Iscrizione alle notifiche non valida.") from None
    return testo


@transaction.atomic
def iscrivi_push(utente: User, dati: Any, dispositivo: str) -> IscrizionePush:
    """`dati` è la PushSubscription del browser."""
    endpoint = dati.get("endpoint") if isinstance(dati, dict) else None
    chiavi = dati.get("keys") if isinstance(dati, dict) else None
    if (
        not isinstance(endpoint, str)
        or len(endpoint) > 1000
        or not canali.endpoint_ammesso(endpoint)
        or not isinstance(chiavi, dict)
    ):
        raise ValidationError("Iscrizione alle notifiche non valida.")
    iscrizione, _ = IscrizionePush.objects.update_or_create(
        endpoint=endpoint,
        defaults={
            "utente": utente,
            "p256dh": _chiave(chiavi.get("p256dh"), 65),
            "auth": _chiave(chiavi.get("auth"), 16),
            "dispositivo": dispositivo,
        },
    )
    if not utente.push_attive:
        utente.push_attive = True
        utente.save(update_fields=["push_attive"])
    vecchie = IscrizionePush.objects.filter(utente=utente)[DISPOSITIVI_MASSIMI:]
    IscrizionePush.objects.filter(pk__in=[i.pk for i in vecchie]).delete()
    return iscrizione


def nome_dispositivo(user_agent: str) -> str:
    def trova(nomi: tuple[tuple[str, str], ...], altro: str) -> str:
        return next((nome for segno, nome in nomi if segno in user_agent), altro)

    browser = trova(
        (("Edg", "Edge"), ("Firefox", "Firefox"), ("Chrome", "Chrome"), ("Safari", "Safari")),
        "Browser",
    )
    sistema = trova(
        (
            ("iPhone", "iPhone"),
            ("iPad", "iPad"),
            ("Android", "Android"),
            ("Windows", "Windows"),
            ("Mac OS", "Mac"),
            ("Linux", "Linux"),
        ),
        "dispositivo sconosciuto",
    )
    return f"{browser} su {sistema}"
