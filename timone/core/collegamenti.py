"""I servizi collegati che l'amministratore configura dal sito, e che cosa manca."""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from django.urls import reverse

from timone.accounts.permessi import e_amministratore

from . import configurazione
from . import forms_configurazione as moduli
from .cose_da_fare import CosaDaFare

GUIDE = "https://github.com/AGESCI-Campania/timone/blob/main/docs/"


@dataclass(frozen=True)
class Collegamento:
    codice: str
    titolo: str
    descrizione: str
    modulo: type[moduli.ModuloConfigurazione]
    attivo: Callable[[], bool]
    guida: str = ""

    @property
    def indirizzo_guida(self) -> str:
        return f"{GUIDE}{self.guida}" if self.guida else ""


def _gruppi() -> bool:
    riga = configurazione.leggi()
    return bool(riga.gruppi_proprietario and configurazione.segreto("gruppi_chiave", riga))


def _drive() -> bool:
    riga = configurazione.leggi()
    return bool(riga.drive_condiviso_id and configurazione.segreto("drive_chiave", riga))


COLLEGAMENTI = {
    c.codice: c
    for c in (
        Collegamento(
            "mailing-list",
            "Mailing list su Google Gruppi",
            "Finché manca la chiave o la casella proprietaria nessuna lista si accende.",
            moduli.GruppiForm,
            _gruppi,
            "google-gruppi.md",
        ),
        Collegamento(
            "drive",
            "Copie delle note spese su Google Drive",
            "Finché manca qualcosa le note pagate restano in coda; poi le copie partono da sole.",
            moduli.DriveForm,
            _drive,
            "google-drive.md",
        ),
        Collegamento(
            "distanze",
            "Distanze stradali",
            "OpenRouteService calcola i chilometri delle note spese. Senza chiave li scrive la "
            "segreteria.",
            moduli.DistanzeForm,
            lambda: bool(configurazione.segreto("distanze_chiave")),
            "installazione.md",
        ),
        Collegamento(
            "newsletter",
            "Avvisi di disiscrizione dalla newsletter",
            "Il segreto con cui OneSignal si fa riconoscere. Senza, le disiscrizioni si leggono ogni "
            "notte.",
            moduli.AvvisiNewsletterForm,
            lambda: bool(configurazione.segreto_onesignal()),
            "newsletter.md",
        ),
        Collegamento(
            "inviti",
            "Inviti su Sestante",
            "Senza token gli accessi si preparano lo stesso, ma l'invito non parte.",
            moduli.InvitiForm,
            lambda: bool(configurazione.segreto("inviti_token")),
            "consegne/sestante.md",
        ),
        Collegamento(
            "errori",
            "Avvisi degli errori",
            "Chi riceve un'email quando una pagina di Timone si interrompe per un errore. L'email dice "
            "solo in quale punto, senza dati delle persone.",
            moduli.ErroriForm,
            lambda: bool(configurazione.errori_destinatari()),
        ),
    )
}


def cose_da_fare(utente: Any) -> Iterable[CosaDaFare]:
    if not e_amministratore(utente) or configurazione.posta_configurata():
        return []
    return [
        CosaDaFare(
            "Configura l'invio delle email: adesso non ne parte nessuna",
            reverse("core:email"),
            urgente=True,
        )
    ]
