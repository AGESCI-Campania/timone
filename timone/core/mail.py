"""Invio delle email come configurato dalla piattaforma: Gmail API, server SMTP o Mailpit.

`PostaConfigurata` è il backend dei MAILERS: legge la configurazione a ogni invio e mette sempre il
mittente configurato. In sviluppo e nei test i MAILERS usano altri backend.
"""

import copy
import logging
import smtplib
import socket
import ssl
from collections.abc import Sequence
from typing import Any

from django.conf import settings
from django.core.mail import EmailMessage
from django.core.mail.backends import smtp
from django.core.mail.backends.base import BaseEmailBackend
from django.views.decorators.debug import sensitive_variables

from . import configurazione, gmail

TEMPO_MASSIMO = 15

for _nome in ("httpx", "httpcore"):  # a livello INFO scrivono gli indirizzi chiamati
    logging.getLogger(_nome).setLevel(logging.WARNING)


class EmailBackend(smtp.EmailBackend):
    """SMTP con il nome EHLO configurabile.

    Django si presenta al server con `socket.getfqdn()`, che nel container è il suo ID: alcuni relay
    (per esempio `smtp-relay.gmail.com`) rifiutano un nome che non sia di dominio completo.
    """

    def __init__(self, *args: Any, local_hostname: str = "", **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.local_hostname = local_hostname

    @property
    def connection_class(self) -> Any:
        classe = super().connection_class
        if not self.local_hostname:
            return classe
        nome = self.local_hostname

        def connetti(*args: Any, **kwargs: Any) -> Any:
            return classe(*args, **{**kwargs, "local_hostname": nome})

        return connetti


def _con_mittente(messaggio: EmailMessage, mittente: str) -> EmailMessage:
    copia = copy.copy(messaggio)
    copia.from_email = mittente
    return copia


class MailpitNonRisponde(Exception):
    """Il messaggio è per l'amministratore."""


def _a_mailpit(messaggi: Sequence[EmailMessage]) -> int:
    """Se non risponde l'errore sale: mai ripiegare sull'invio vero."""
    host, porta = settings.MAILPIT_SMTP
    server = EmailBackend(
        alias="default", host=host, port=porta, use_tls=False, timeout=TEMPO_MASSIMO
    )
    try:
        return server.send_messages(messaggi)
    except OSError, smtplib.SMTPException:
        raise MailpitNonRisponde(
            "Mailpit non risponde: controlla che il servizio sia acceso sul server."
        ) from None


class PostaConfigurata(BaseEmailBackend):
    @sensitive_variables()
    def send_messages(self, email_messages: Sequence[EmailMessage]) -> int:
        """Solleva `PostaNonConfigurata` se l'invio non è configurato."""
        if not email_messages:
            return 0
        posta = configurazione.posta()
        messaggi = [_con_mittente(m, posta.mittente) for m in email_messages]
        if posta.modo == configurazione.Modo.GOOGLE:
            return gmail.invia(messaggi, chiave=posta.chiave, casella=posta.indirizzo)
        if posta.modo == configurazione.Modo.MAILPIT:
            return _a_mailpit(messaggi)
        server = EmailBackend(
            alias="default",
            host=posta.server,
            port=posta.porta,
            username=posta.utente,
            password=posta.password,
            use_tls=posta.sicurezza == configurazione.Sicurezza.STARTTLS,
            use_ssl=posta.sicurezza == configurazione.Sicurezza.SSL,
            timeout=TEMPO_MASSIMO,
            local_hostname=posta.ehlo,
        )
        return server.send_messages(messaggi)


# Dal più preciso al più generico: quasi tutti sono anche OSError
_SPIEGAZIONI: tuple[tuple[type[Exception], str], ...] = (
    (smtplib.SMTPAuthenticationError, "Il server non accetta utente e password."),
    (
        smtplib.SMTPNotSupportedError,
        "Il server non offre la sicurezza scelta o l'accesso con password.",
    ),
    (smtplib.SMTPSenderRefused, "Il server non accetta l'indirizzo del mittente."),
    (smtplib.SMTPRecipientsRefused, "Il server non accetta il destinatario."),
    (smtplib.SMTPServerDisconnected, "Il server ha chiuso il collegamento: controlla la porta."),
    (smtplib.SMTPException, "Il server ha rifiutato il messaggio."),
    (
        ssl.SSLCertVerificationError,
        "Il certificato del server non è valido per quel nome: controlla il nome del server.",
    ),
    (ssl.SSLError, "Il collegamento sicuro non riesce: controlla sicurezza e porta."),
    (socket.gaierror, "Il server non si trova: controlla il nome."),
    (TimeoutError, "Il server non risponde: controlla nome e porta."),
    (ConnectionRefusedError, "Il server rifiuta il collegamento: controlla la porta."),
    (OSError, "Il server non è raggiungibile."),
    (UnicodeError, "Utente, password o server contengono caratteri che il server non accetta."),
)


def spiega(errore: Exception) -> str:
    """Per l'amministratore: mai il testo dell'errore, in cui il server ripete indirizzi e altro."""
    if isinstance(
        errore, (gmail.ErroreGmail, configurazione.PostaNonConfigurata, MailpitNonRisponde)
    ):
        return str(errore)
    for tipo, testo in _SPIEGAZIONI:
        if isinstance(errore, tipo):
            return testo
    return f"L'invio non è riuscito ({type(errore).__name__})."
