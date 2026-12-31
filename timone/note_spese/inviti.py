"""Note compilate da chi non ha un account: invito, invio, codice di conferma, verifica dell'identità.

Il link arriva solo via email. All'invio parte un codice verso la stessa casella: chi ha avuto il link
da altri non lo riceve. Senza codice la nota è inviata lo stesso, ma non si approva finché la segreteria
non ha verificato in un altro modo chi l'ha scritta.
"""

import datetime
import secrets
from typing import Any

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import constant_time_compare
from django.utils.formats import date_format

from timone.core.cifratura import impronta
from timone.core.limiti import consenti
from timone.core.storico import registra

from . import codice_fiscale, link
from .interfacce import Persona, piattaforma
from .models import LinkNota, NotaSpese, Stato
from .passaggi import blocca, motivo_scritto, richiedi_segreteria
from .visibilita import e_beneficiario

Verifica = LinkNota.Verifica

ORE_CODICE = 24
TENTATIVI = 5
CODICI_ALL_ORA = 5
NON_PARTITA = (
    "L'email non è partita: controlla l'indirizzo e le impostazioni delle email, poi riprova."
)


def _bloccato(nota: NotaSpese) -> LinkNota:
    trovato = LinkNota.objects.select_for_update(of=("self",)).filter(nota=nota).first()
    if trovato is None:
        raise ValidationError("Per questa nota non c'è nessun link.")
    trovato.nota = nota
    return trovato


# --- Link: segreteria ---------------------------------------------------------------------


def ha_account(persona: Persona) -> bool:
    """Chi ha un account entra da lì: niente link."""
    tipo, _, pk = persona.chiave.partition("-")
    utente = piattaforma().utente_del_capo(int(pk)) if tipo == "capo" else None
    return utente is not None and utente.is_active


@transaction.atomic
def _prepara(nota: NotaSpese, utente: Any, email: str) -> LinkNota:
    richiedi_segreteria(utente)
    nota = blocca(nota)
    if nota.stato in link.FINITE:
        raise ValidationError("La nota è conclusa: il link non serve più.")
    scade = timezone.now() + link.DURATA
    trovato = LinkNota.objects.select_for_update(of=("self",)).filter(nota=nota).first()
    if trovato is None:
        trovato = LinkNota(nota=nota, email=email, scade_il=scade)
    else:
        trovato.versione += 1  # quello mandato prima smette di funzionare
        trovato.annullato_il = None
        trovato.codice_impronta = ""
        if trovato.email != email and trovato.verifica == Verifica.CODICE:
            trovato.verificata_il, trovato.verifica = None, ""  # valeva per l'altra casella
        trovato.email, trovato.scade_il = email, scade
    trovato.nota = nota
    trovato.full_clean(exclude=["nota"])
    trovato.save()
    registra(
        "nota.link", nota, utente=utente, descrizione="Link per compilare la nota mandato via email"
    )
    return trovato


def manda_link(
    nota: NotaSpese, utente: Any, email: str, *, messaggio: str = "", copia: bool = False
) -> None:
    """La copia va solo all'indirizzo istituzionale della segreteria, mai a un altro."""
    preparato = _prepara(nota, utente, email.strip())
    valori: dict[str, object] = {
        "messaggio": messaggio.strip(),
        "scadenza": date_format(timezone.localtime(preparato.scade_il), "j F Y"),
    }
    if not link.spedisci(preparato, "nota_link", valori):
        raise ValidationError(NON_PARTITA)
    if copia:
        segreteria = piattaforma().email_segreteria()
        if not segreteria:
            raise ValidationError(
                "Il link è partito, la copia no: nelle impostazioni manca l'email della segreteria."
            )
        persona = str(nota.beneficiario)
        if not link.spedisci(
            preparato, "nota_link_copia", {**valori, "persona": persona}, a=segreteria
        ):
            raise ValidationError("Il link è partito, la copia alla segreteria no.")


@transaction.atomic
def annulla_link(nota: NotaSpese, utente: Any) -> None:
    richiedi_segreteria(utente)
    trovato = _bloccato(blocca(nota))
    trovato.versione += 1
    trovato.annullato_il = timezone.now()
    trovato.codice_impronta = ""
    trovato.save()
    registra("nota.link_annullato", nota, utente=utente, descrizione="Link annullato")


# --- Dati fiscali e invio: la persona --------------------------------------------------------


def manca_codice_fiscale(nota: NotaSpese) -> bool:
    """Per i soci fa fede l'anagrafica, che non si cambia da qui."""
    return nota.esterno_id is not None and not piattaforma().codice_fiscale(nota)


@transaction.atomic
def salva_codice_fiscale(nota: NotaSpese, ospite: link.Ospite, testo: str) -> None:
    if not e_beneficiario(ospite, nota):
        raise PermissionDenied
    nota = blocca(nota)
    if nota.stato != Stato.BOZZA or nota.esterno_id is None:
        raise ValidationError("In questo momento il codice fiscale non si può scrivere.")
    piattaforma().salva_codice_fiscale(nota.esterno_id, codice_fiscale.normalizza(testo))


# --- Codice di conferma ----------------------------------------------------------------------


def _impronta(trovato: LinkNota, codice: str) -> str:
    return impronta("note_spese.codice", f"{trovato.pk}:{trovato.versione}:{codice}")


@transaction.atomic
def _nuovo_codice(nota: NotaSpese, utente: Any) -> tuple[LinkNota, str]:
    if not e_beneficiario(utente, nota):
        richiedi_segreteria(utente)
    nota = blocca(nota)
    trovato = _bloccato(nota)
    if nota.numero is None or not trovato.da_verificare or nota.stato in link.FINITE:
        raise ValidationError("In questo momento il codice non serve.")
    if trovato.annullato_il:
        raise ValidationError("Il link è annullato: prima mandane uno nuovo.")
    if not consenti("nota_codice", trovato.pk, massimo=CODICI_ALL_ORA, secondi=3600):
        raise ValidationError("Troppi codici richiesti: riprova fra un'ora.")
    codice = f"{secrets.randbelow(1_000_000):06d}"
    adesso = timezone.now()
    trovato.codice_impronta = _impronta(trovato, codice)
    trovato.codice_scade_il = adesso + datetime.timedelta(hours=ORE_CODICE)
    trovato.codice_tentativi = 0
    trovato.scade_il = max(trovato.scade_il, adesso + link.DURATA)
    trovato.save()
    registra("nota.codice", nota, utente=utente, descrizione="Codice di conferma mandato via email")
    return trovato, codice


def manda_codice(nota: NotaSpese, utente: Any) -> None:
    """Solo alla persona: la segreteria può farlo ripartire, ma non lo vede."""
    trovato, codice = _nuovo_codice(nota, utente)
    if not link.spedisci(trovato, "nota_codice", {"codice": codice, "nota": trovato.nota}):
        raise ValidationError(NON_PARTITA)


def conferma_codice(nota: NotaSpese, ospite: Any, testo: str) -> None:
    """I tentativi sbagliati si contano anche se poi si torna indietro con un errore."""
    if not isinstance(ospite, link.Ospite) or not e_beneficiario(ospite, nota):
        raise PermissionDenied
    with transaction.atomic():
        nota = blocca(nota)
        trovato = _bloccato(nota)
        if not trovato.da_verificare:
            return
        usabile = (
            trovato.codice_impronta
            and trovato.codice_scade_il
            and trovato.codice_scade_il > timezone.now()
            and trovato.codice_tentativi < TENTATIVI
        )
        giusto = usabile and constant_time_compare(
            trovato.codice_impronta, _impronta(trovato, "".join(testo.split()))
        )
        if giusto:
            _verificata(trovato, Verifica.CODICE)
            registra(
                "nota.identita", nota, descrizione="Identità confermata con il codice via email"
            )
        elif usabile:
            trovato.codice_tentativi += 1
            trovato.save(update_fields=["codice_tentativi"])
    if not usabile:
        raise ValidationError({"codice": "Il codice non vale più: fattene mandare un altro."})
    if not giusto:
        raise ValidationError({"codice": "Il codice non è giusto: controlla l'ultima email."})


# --- Identità --------------------------------------------------------------------------------


def _verificata(trovato: LinkNota, come: str) -> None:
    trovato.verificata_il, trovato.verifica = timezone.now(), come
    trovato.codice_impronta = ""
    trovato.save()


def da_verificare(nota: NotaSpese) -> bool:
    trovato = link.di(nota)
    return trovato is not None and trovato.da_verificare


def richiedi_identita(nota: NotaSpese) -> None:
    if LinkNota.objects.filter(
        nota=nota, aperto_il__isnull=False, verificata_il__isnull=True
    ).exists():
        raise ValidationError(
            "Prima va confermata l'identità di chi ha compilato la nota: rimanda il codice o "
            "registra come l'hai verificata."
        )


@transaction.atomic
def verifica_identita(nota: NotaSpese, utente: Any, come: str) -> None:
    """Fatta fuori da Timone, per esempio per telefono. Resta scritto chi l'ha fatta e come."""
    richiedi_segreteria(utente)
    come = motivo_scritto(come)
    nota = blocca(nota)
    trovato = _bloccato(nota)
    if nota.numero is None or not trovato.da_verificare:
        raise ValidationError("In questo momento non c'è nessuna identità da verificare.")
    _verificata(trovato, Verifica.SEGRETERIA)
    registra(
        "nota.identita",
        nota,
        utente=utente,
        descrizione=f"Identità verificata dalla segreteria: {come}",
    )


def riconosci_accesso(nota: NotaSpese, utente: Any) -> None:
    """Se la nota la invia il titolare dal proprio account, chi è lo dice già l'accesso. Non vale se
    un altro lo sta usando al posto suo."""
    if isinstance(utente, link.Ospite) or getattr(utente, "utente_reale", None):
        return
    trovato = LinkNota.objects.select_for_update(of=("self",)).filter(nota=nota).first()
    if trovato and trovato.da_verificare and e_beneficiario(utente, nota):
        _verificata(trovato, Verifica.ACCESSO)
