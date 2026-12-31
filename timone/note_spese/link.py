"""Link per compilare una nota senza account: chiave, ospite, email. I servizi stanno in `inviti.py`.

La chiave vale come una password della sola nota: non si salva, non va nello storico né nei log e viaggia
solo nelle email. Chi la usa diventa un `Ospite`, che per i servizi è il titolare di quella nota e per
tutto il resto della piattaforma un visitatore qualsiasi.
"""

import datetime
import logging
from typing import Any

from django.contrib.auth.models import AnonymousUser
from django.db import transaction
from django.http import HttpRequest
from django.urls import reverse
from django.utils import timezone
from django.utils.crypto import constant_time_compare

from timone.core.cifratura import impronta
from timone.core.posta import invia

from .models import LinkNota, NotaSpese, Stato

log = logging.getLogger("timone.note_spese")

DURATA = datetime.timedelta(days=30)  # dall'ultima email o dall'ultimo accesso
SESSIONE = "nota_con_link"
ORE_SESSIONE = 8
FINITE = (Stato.LIQUIDATA, Stato.RESPINTA, Stato.ANNULLATA, Stato.DECADUTA)


class Ospite(AnonymousUser):
    """Chi è entrato con il link di una nota. `is_authenticated` resta falso."""

    def __init__(self, link: LinkNota) -> None:
        super().__init__()
        self.link = link
        self.nota_id = link.nota_id


def account(utente: Any) -> Any:
    """L'utente per le chiavi esterne: un ospite non ha un account."""
    return None if isinstance(utente, Ospite) else utente


def di(nota: Any) -> LinkNota | None:
    return getattr(nota, "link", None) if isinstance(nota, NotaSpese) else None


# --- Chiave -------------------------------------------------------------------------------


def chiave(link: LinkNota) -> str:
    return f"{link.pk}-{impronta('note_spese.link', f'{link.pk}:{link.versione}')}"


def percorso(link: LinkNota) -> str:
    """La chiave sta nella ricerca, che il server web non scrive nei log."""
    return f"{reverse('note_spese:entra')}?chiave={chiave(link)}"


def trova(testo: str) -> LinkNota | None:
    """Il link valido con quella chiave."""
    pk = testo.partition("-")[0]
    if not (pk.isascii() and pk.isdecimal()) or len(pk) > 18:
        return None
    link = LinkNota.objects.select_related("nota").filter(pk=pk).first()
    if link is None or not constant_time_compare(testo, chiave(link)) or not link.valido:
        return None
    return link


# --- Sessione -----------------------------------------------------------------------------


@transaction.atomic
def apri(request: HttpRequest, link: LinkNota) -> None:
    """La sessione ricorda la nota, non la chiave."""
    request.session.flush()  # niente resta di chi ha usato prima lo stesso browser
    request.session.set_expiry(ORE_SESSIONE * 3600)
    request.session[SESSIONE] = [link.pk, link.versione]
    adesso = timezone.now()
    link = LinkNota.objects.select_for_update(of=("self",)).select_related("nota").get(pk=link.pk)
    if link.nota.stato == Stato.BOZZA:
        link.aperto_il = link.aperto_il or adesso
    if link.nota.stato not in FINITE:
        link.scade_il = adesso + DURATA
    link.save(update_fields=["aperto_il", "scade_il"])


def ospite(request: HttpRequest) -> Ospite | None:
    """Ricontrolla il link a ogni richiesta: uno annullato chiude subito anche le pagine aperte."""
    dati = request.session.get(SESSIONE)
    if not dati or request.user.is_authenticated:
        return None
    link = LinkNota.objects.filter(pk=dati[0], versione=dati[1]).first()
    return Ospite(link) if link and link.valido else None


# --- Email --------------------------------------------------------------------------------


def nome_di(nota: NotaSpese) -> str:
    persona = nota.capo or nota.esterno
    return persona.nome if persona else ""


def spedisci(link: LinkNota, modello: str, valori: dict[str, object], *, a: str = "") -> bool:
    """Subito: va chiamata a transazione conclusa. Falso se non parte; nei log mai indirizzo o chiave."""
    try:
        invia(
            modello,
            a or link.email,
            {"nome": nome_di(link.nota), "evento": link.nota.evento, **valori},
            percorso=percorso(link),
        )
    except Exception as errore:
        log.error("Email «%s» non inviata: %s", modello, type(errore).__name__)
        return False
    return True


def avvisa(nota: NotaSpese, modello: str, titolo: str, testo: str) -> bool:
    """Un avviso sulla nota a chi la segue con il link. Falso se non ha un link in vigore."""
    link = di(nota)
    if link is None or link.annullato_il is not None:
        return False
    link.scade_il = max(link.scade_il, timezone.now() + DURATA)
    link.save(update_fields=["scade_il"])
    transaction.on_commit(lambda: spedisci(link, modello, {"titolo": titolo, "testo": testo}))
    return True
