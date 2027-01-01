"""Le sezioni di «Impostazioni» che riguardano tutta la piattaforma."""

from typing import Any

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from timone.accounts.permessi import e_amministratore, e_segreteria

from . import aggiornamenti, configurazione, informativa
from .canali import push_configurate
from .collegamenti import COLLEGAMENTI
from .forms import ImpostazioniForm
from .impostazioni import Pannello, Stato
from .models import Impostazioni, TestoEmail
from .storico import registra


def _modulo_generale(dati: Any) -> ImpostazioniForm:
    return ImpostazioniForm(dati, instance=Impostazioni.corrente())


@transaction.atomic
def _salva_generale(form: ImpostazioniForm, utente: Any) -> None:
    riga = form.save()
    registra("impostazioni.modificate", riga, utente=utente, campi=form.changed_data)


def _stato_generale() -> Stato:
    if Impostazioni.corrente().richieste_accesso_aperte:
        return Stato("Richieste di accesso aperte", "success")
    return Stato("Richieste di accesso chiuse")


def _stato_email() -> Stato:
    if not configurazione.posta_configurata():
        return Stato("Non configurata", "warning")
    if configurazione.mailpit_attivo():
        return Stato("Mailpit: le email non escono", "warning")
    return Stato(configurazione.leggi().get_email_modo_display(), "success")


def _stato_collegamenti() -> Stato:
    attivi = sum(c.attivo() for c in COLLEGAMENTI.values())
    return Stato(
        f"{attivi} configurati su {len(COLLEGAMENTI)}"
        if attivi != 1
        else f"1 configurato su {len(COLLEGAMENTI)}",
        "success" if attivi == len(COLLEGAMENTI) else "secondary",
    )


def _servizi() -> dict[str, Any]:
    return {
        "servizi": [
            ("Accesso con Sestante", bool(settings.SOCIALACCOUNT_PROVIDERS)),
            *((c.titolo, c.attivo()) for c in COLLEGAMENTI.values()),
            ("Notifiche push", push_configurate()),
            ("Aggiornamento dal web", aggiornamenti.installato()),
        ]
    }


def _stato_testi() -> Stato:
    cambiati = TestoEmail.objects.count()
    if not cambiati:
        return Stato("Originali")
    return Stato(f"{cambiati} modificati" if cambiati > 1 else "1 modificato")


def _stato_informativa() -> Stato:
    versione = informativa.pubblicata()
    if versione is None or versione.pubblicata_il is None:
        return Stato("Da pubblicare", "warning")
    giorno = f"{timezone.localtime(versione.pubblicata_il):%d/%m/%Y}"
    if informativa.bozza():
        return Stato(f"Pubblicata il {giorno}, con una bozza in corso", "warning")
    return Stato(f"Pubblicata il {giorno}", "success")


def _versioni() -> dict[str, Any]:
    return {
        "installata": aggiornamenti.versione_installata(),
        "release": aggiornamenti.ReleaseGitHub.corrente(),
    }


def _stato_aggiornamenti() -> Stato:
    if aggiornamenti.disponibile():
        ultima = aggiornamenti.ReleaseGitHub.corrente().versione
        return Stato(f"Disponibile la {ultima}", "warning")
    return Stato(f"Versione {aggiornamenti.versione_installata()}")


PANNELLI = (
    Pannello(
        "Generale",
        "",
        "core:impostazioni",
        e_segreteria,
        1,
        _stato_generale,
        _modulo_generale,
        _salva_generale,
        guida="manuale:impostazioni#generale",
    ),
    Pannello(
        "Email",
        "Da dove partono le email, con una prova di invio.",
        "core:email",
        e_amministratore,
        4,
        _stato_email,
        guida="email.md",
    ),
    Pannello(
        "Collegamenti",
        "I servizi esterni usati da Timone.",
        "core:collegamenti",
        e_segreteria,
        5,
        _stato_collegamenti,
        template="core/_servizi.html",
        contesto=_servizi,
        apribile=e_amministratore,
        guida="manuale:amministratore#collegamenti",
    ),
    Pannello(
        "Testi delle email",
        "Cambia i messaggi che Timone manda, con anteprima e ritorno all'originale.",
        "core:testi",
        e_segreteria,
        10,
        _stato_testi,
        guida="manuale:impostazioni#testi-delle-email",
    ),
    Pannello(
        "Informativa sulla privacy",
        "Prepara una nuova versione. La pubblica un amministratore.",
        "core:informativa_modifica",
        e_segreteria,
        20,
        _stato_informativa,
        guida="manuale:impostazioni#informativa-sulla-privacy",
    ),
    Pannello(
        "Conservazione dei dati",
        "Quanto durano i dati e che cosa è già stato tolto.",
        "core:conservazione",
        e_segreteria,
        30,
        lambda: Stato("Automatica"),
        guida="manuale:impostazioni#conservazione-dei-dati",
    ),
    Pannello(
        "Aggiornamenti",
        "Versione installata e aggiornamento del server.",
        "core:aggiornamenti",
        e_amministratore,
        90,
        _stato_aggiornamenti,
        template="core/_versioni.html",
        contesto=_versioni,
        guida="manuale:amministratore#aggiornare-timone-dal-sito",
    ),
)
