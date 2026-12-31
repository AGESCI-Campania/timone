"""Invio delle email con i testi modificabili: HTML e testo semplice (D-16, D-75)."""

import logging
from collections.abc import Mapping

from django.conf import settings
from django.core.mail import EmailMessage, EmailMultiAlternatives
from django.db import transaction
from django.template.loader import render_to_string

from .models import Impostazioni
from .testi import componi, modello, testo_attuale

log = logging.getLogger("timone.posta")

PREFISSO = "[Timone] "


def indirizzo_completo(percorso: str) -> str:
    """URL assoluto di un percorso interno; stringa vuota per tutto il resto."""
    if not percorso.startswith("/") or percorso.startswith(("//", "/\\")):
        return ""
    return settings.BASE_URL.rstrip("/") + percorso


def invia(
    codice: str, destinatario: str, valori: Mapping[str, object], *, percorso: str = ""
) -> None:
    """Spedisce subito il modello `codice`: va chiamata dopo la conferma della transazione.

    `percorso` interno = pulsante «Apri in Timone». Solleva se l'invio non riesce.
    """
    m = modello(codice)
    if m is None:
        raise LookupError(f"Testo di email non registrato: {codice}")
    oggetto, testo, html = componi(m, *testo_attuale(m), valori)
    contesto = {
        "oggetto": oggetto,
        "testo": testo,
        "html": html,
        "collegamento": indirizzo_completo(percorso),
        "email_segreteria": Impostazioni.corrente().email_segreteria,
        "base_url": settings.BASE_URL,
    }
    messaggio = EmailMultiAlternatives(
        PREFISSO + oggetto,
        render_to_string("core/email/messaggio.txt", contesto),
        to=[destinatario],
    )
    messaggio.attach_alternative(
        render_to_string("core/email/messaggio.html", contesto), "text/html"
    )
    messaggio.send()


def invia_dopo_il_commit(codice: str, destinatario: str, valori: Mapping[str, object]) -> None:
    """A un indirizzo che non è quello degli avvisi di un utente. Un errore resta solo nei log,
    senza il testo: il server di posta vi ripete l'indirizzo."""

    def spedisci() -> None:
        try:
            invia(codice, destinatario, valori)
        except Exception as errore:
            log.error("Email «%s» non inviata: %s", codice, type(errore).__name__)

    transaction.on_commit(spedisci)


def invia_prova(destinatario: str) -> None:
    """Solleva se non parte: `core.mail.spiega` ne dà il motivo."""
    EmailMessage(
        f"{PREFISSO}Email di prova",
        "Questa è un'email di prova: l'invio da Timone funziona.\n",
        to=[destinatario],
    ).send()
