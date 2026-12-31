"""Canali degli avvisi: email e Web Push (D-16). Li chiama solo `core.notifiche`."""

import json
import logging
import re
from typing import Any
from urllib.parse import urlsplit

import requests
from django.conf import settings
from django.utils.text import Truncator
from pywebpush import WebPushException, webpush

from . import configurazione, posta, testi
from .models import IscrizionePush
from .notifiche import Avviso

log = logging.getLogger("timone.notifiche")

GENERICO = "avviso"
SERVIZI_PUSH = (  # l'indirizzo lo manda il browser: il server chiama solo i servizi push noti
    re.compile(r"fcm\.googleapis\.com"),
    re.compile(r"([a-z0-9-]+\.)*push\.services\.mozilla\.com"),
    re.compile(r"([a-z0-9-]+\.)*push\.apple\.com"),
    re.compile(r"([a-z0-9-]+\.)*notify\.windows\.com"),
)
DURATA_PUSH = 24 * 3600


def email(utente: Any, avviso: Avviso) -> None:
    codice = avviso.modello
    if testi.modello(codice) is None:
        if codice:
            log.warning("Testo di email non registrato: %s. Uso quello generico.", codice)
        codice = GENERICO
    valori = {
        "nome": utente.capo.nome if utente.capo else utente.first_name or utente.email,
        "titolo": avviso.titolo,
        "testo": avviso.testo,
        **avviso.valori,
    }
    posta.invia(codice, utente.indirizzo_avvisi, valori, percorso=avviso.url)


def endpoint_ammesso(endpoint: str) -> bool:
    try:
        parti = urlsplit(endpoint)
        porta = parti.port
    except ValueError:
        return False
    host = parti.hostname or ""
    return (
        parti.scheme == "https"
        and porta in (None, 443)
        and not parti.username
        and any(servizio.fullmatch(host) for servizio in SERVIZI_PUSH)
    )


def push_configurate() -> bool:
    return bool(settings.VAPID_PUBLIC_KEY and settings.VAPID_PRIVATE_KEY)


def _mittente() -> str:
    """Recapito richiesto dal protocollo VAPID: un indirizzo https o mailto."""
    if settings.BASE_URL.startswith("https://"):
        return settings.BASE_URL
    return f"mailto:{configurazione.indirizzo_mittente() or 'timone@example.org'}"


def push(utente: Any, avviso: Avviso) -> None:
    if not push_configurate() or not utente.push_attive:
        return
    contenuto = json.dumps(
        {
            "titolo": Truncator(avviso.titolo).chars(80),
            "testo": Truncator(avviso.testo).chars(200),
            "url": avviso.url if posta.indirizzo_completo(avviso.url) else "/",
        }
    )
    for iscrizione in IscrizionePush.objects.filter(utente=utente):
        _spedisci(iscrizione, contenuto)


def _spedisci(iscrizione: IscrizionePush, contenuto: str) -> None:
    if not endpoint_ammesso(iscrizione.endpoint):
        iscrizione.delete()
        return
    with requests.Session() as sessione:
        sessione.max_redirects = 0
        try:
            webpush(
                {
                    "endpoint": iscrizione.endpoint,
                    "keys": {"p256dh": iscrizione.p256dh, "auth": iscrizione.auth},
                },
                data=contenuto,
                vapid_private_key=settings.VAPID_PRIVATE_KEY,
                vapid_claims={"sub": _mittente()},
                ttl=DURATA_PUSH,
                timeout=10,
                requests_session=sessione,
            )
        except WebPushException as errore:
            stato = errore.response.status_code if errore.response is not None else None
            if stato in (404, 410):  # iscrizione scaduta o tolta dal browser
                iscrizione.delete()
            else:
                log.warning("Notifica push non inviata (iscrizione %s): %s", iscrizione.pk, stato)
        except Exception as errore:  # un dispositivo che non va non ferma gli altri
            log.warning(
                "Notifica push non inviata (iscrizione %s): %s",
                iscrizione.pk,
                type(errore).__name__,
            )
