"""L'unico modulo che legge e scrive la configurazione di email e servizi collegati.

Si rilegge dal database a ogni uso, senza cache: una modifica vale subito, anche per lo scheduler. I
segreti sono cifrati con `core.cifratura`; se non si leggono più valgono come mancanti.
"""

import logging
import secrets
from collections.abc import Collection
from dataclasses import dataclass, field
from email.headerregistry import Address
from typing import Any

from django.core.exceptions import ImproperlyConfigured
from django.db import transaction
from django.views.decorators.debug import sensitive_variables

from .cifratura import ValoreIllegibile, cifra, decifra
from .models import Configurazione
from .storico import registra

log = logging.getLogger("timone.configurazione")

Modo = Configurazione.ModoEmail
Sicurezza = Configurazione.Sicurezza

SEGRETI = (
    "gmail_chiave",
    "smtp_password",
    "gruppi_chiave",
    "drive_chiave",
    "distanze_chiave",
    "onesignal_segreto",
    "inviti_token",
)
# Chiave di un account di servizio -> campo con l'indirizzo dell'account, che non è un segreto
ACCOUNT = {
    "gmail_chiave": "gmail_account",
    "gruppi_chiave": "gruppi_account",
    "drive_chiave": "drive_account",
}
LUNGHEZZA_SEGRETO = 32
# Con Mailpit attivo e nessuna casella configurata: un dominio che non può esistere (RFC 2606)
MITTENTE_DI_PROVA = "timone@prova.invalid"


class PostaNonConfigurata(Exception):
    """Nessuna email può partire. Il messaggio è per l'amministratore."""


# --- Lettura --------------------------------------------------------------------------------


def leggi() -> Configurazione:
    # Senza riga valgono i valori iniziali: nessuna scrittura durante una lettura
    return Configurazione.objects.filter(pk=1).first() or Configurazione(pk=1)


def inserito(riga: Configurazione, nome: str) -> bool:
    return bool(getattr(riga, f"{nome}_cifrato"))


@sensitive_variables()
def segreto(nome: str, riga: Configurazione | None = None) -> str:
    """Il valore in chiaro, da usare e non conservare. Vuoto se manca o non si decifra."""
    cifrato = getattr(riga or leggi(), f"{nome}_cifrato")
    try:
        return decifra(cifrato)
    except ValoreIllegibile, ImproperlyConfigured:
        log.error("Configurazione: %s non si decifra, va inserito di nuovo", nome)
        return ""


def gruppi_dominio() -> str:
    return leggi().gruppi_dominio


def gruppi_proprietario() -> str:
    return leggi().gruppi_proprietario


def drive_condiviso_id() -> str:
    return leggi().drive_condiviso_id


def errori_destinatari() -> list[str]:
    return leggi().errori_destinatari.split()


def segreto_onesignal() -> str:
    """Vuoto, quindi avvisi spenti, se manca o è troppo corto."""
    valore = segreto("onesignal_segreto")
    return valore if len(valore) >= LUNGHEZZA_SEGRETO else ""


@dataclass(frozen=True)
class Posta:
    """Tutto ciò che serve per spedire. I segreti non compaiono nella rappresentazione."""

    modo: str
    indirizzo: str
    mittente: str
    chiave: str = field(default="", repr=False)
    server: str = ""
    porta: int = 0
    sicurezza: str = ""
    utente: str = ""
    password: str = field(default="", repr=False)
    ehlo: str = ""


@sensitive_variables()
def posta() -> Posta:
    """Solleva `PostaNonConfigurata` se manca qualcosa: nessun invio a metà."""
    riga = leggi()
    if riga.email_modo == Modo.GOOGLE:
        chiave = segreto("gmail_chiave", riga)
        if not chiave or not riga.gmail_casella:
            raise PostaNonConfigurata("Manca la chiave di Google o la casella mittente.")
        return Posta(
            riga.email_modo, riga.gmail_casella, _mittente(riga, riga.gmail_casella), chiave=chiave
        )
    if riga.email_modo == Modo.SMTP:
        password = segreto("smtp_password", riga)
        if not riga.smtp_server or not riga.smtp_mittente:
            raise PostaNonConfigurata("Manca il server o l'indirizzo del mittente.")
        if riga.smtp_utente and not password:
            raise PostaNonConfigurata("Manca la password del server.")
        return Posta(
            riga.email_modo,
            riga.smtp_mittente,
            _mittente(riga, riga.smtp_mittente),
            server=riga.smtp_server,
            porta=riga.smtp_porta,
            sicurezza=riga.smtp_sicurezza,
            utente=riga.smtp_utente,
            password=password,
            ehlo=riga.smtp_ehlo,
        )
    if riga.email_modo == Modo.MAILPIT:
        indirizzo = riga.gmail_casella or riga.smtp_mittente or MITTENTE_DI_PROVA
        return Posta(riga.email_modo, indirizzo, _mittente(riga, indirizzo))
    raise PostaNonConfigurata("L'invio delle email non è configurato.")


def _mittente(riga: Configurazione, indirizzo: str) -> str:
    return str(Address(display_name=riga.mittente_nome, addr_spec=indirizzo))


def mailpit_attivo() -> bool:
    """Le email non escono: vanno tutte a Mailpit."""
    return leggi().email_modo == Modo.MAILPIT


def posta_configurata() -> bool:
    try:
        posta()
    except PostaNonConfigurata:
        return False
    return True


def indirizzo_mittente() -> str:
    try:
        return posta().indirizzo
    except PostaNonConfigurata:
        return ""


# --- Scrittura ------------------------------------------------------------------------------


def bloccata() -> Configurazione:
    """La riga da modificare, dentro una transazione: due salvataggi insieme non si mescolano."""
    Configurazione.objects.get_or_create(pk=1)
    return Configurazione.objects.select_for_update().get(pk=1)


@sensitive_variables("valore")
def imposta_segreto(riga: Configurazione, nome: str, valore: str, account: str = "") -> None:
    """Sulla riga, senza salvare."""
    if nome not in SEGRETI:
        raise LookupError(nome)
    setattr(riga, f"{nome}_cifrato", cifra(valore))
    if nome in ACCOUNT:
        setattr(riga, ACCOUNT[nome], account)


def salva(riga: Configurazione, campi: Collection[str], *, utente: Any) -> None:
    """Nella transazione di `bloccata()`. Nello storico i nomi dei campi, mai i valori."""
    if campi:
        riga.save()
        registra("configurazione.modificata", riga, utente=utente, campi=sorted(campi))


@transaction.atomic
def togli_segreto(nome: str, *, utente: Any) -> bool:
    riga = bloccata()
    if not inserito(riga, nome):
        return False
    imposta_segreto(riga, nome, "")
    riga.save()
    registra("configurazione.segreto_tolto", riga, utente=utente, campi=[nome])
    return True


@transaction.atomic
def spegni_posta(*, utente: Any) -> None:
    riga = bloccata()
    if riga.email_modo:
        riga.email_modo = Modo.SPENTO
        salva(riga, ["email_modo"], utente=utente)


@transaction.atomic
def usa_mailpit(*, utente: Any) -> None:
    """I dati di Google e del server SMTP restano: cambia solo il modo."""
    riga = bloccata()
    if riga.email_modo != Modo.MAILPIT:
        riga.email_modo = Modo.MAILPIT
        salva(riga, ["email_modo"], utente=utente)


@sensitive_variables()
@transaction.atomic
def genera_segreto_onesignal(*, utente: Any) -> str:
    """Lo restituisce una volta sola, a chi deve copiarlo su OneSignal."""
    riga = bloccata()
    nuovo = secrets.token_hex(32)
    imposta_segreto(riga, "onesignal_segreto", nuovo)
    salva(riga, ["onesignal_segreto"], utente=utente)
    return nuovo
