"""Richieste di accesso (D-65), collegamenti dopo il primo accesso (D-66) ed email da sistemare
per i delegati (D-42).

La pagina pubblica chiama solo `ricevi`, che fa sempre lo stesso lavoro: la risposta non dice se il
codice esiste né se l'email è giusta, neanche nei tempi. Il confronto con l'anagrafica lo fa dopo
`verifica_ricevute`, dallo scheduler o quando la segreteria apre la coda.
"""

from dataclasses import dataclass
from typing import Any

from django.core.exceptions import ValidationError
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from timone.anagrafica.models import Capo
from timone.core import posta
from timone.core.notifiche import Avviso, avvisa
from timone.core.storico import registra

from . import collegamenti, inviti
from .models import RichiestaAccesso, User
from .permessi import puo_gestire

Tipo = RichiestaAccesso.Tipo
Stato = RichiestaAccesso.Stato


def ricevi(codice_socio: str, email_dichiarata: str, email_accesso: str = "") -> None:
    """Dalla pagina pubblica: nessun controllo, nessuna lettura."""
    RichiestaAccesso.objects.create(
        tipo=Tipo.ACCESSO,
        stato=Stato.RICEVUTA,
        codice_socio=codice_socio,
        email_dichiarata=email_dichiarata.lower(),
        email_accesso=(email_accesso or email_dichiarata).lower(),
    )


@transaction.atomic
def chiedi_collegamento(utente: User, codice_socio: str) -> None:
    """Dopo il primo accesso. Il codice inesistente non si segnala a chi scrive: lo vede la
    segreteria. Una nuova richiesta sostituisce quella in attesa."""
    if utente.capo_id:
        raise ValidationError("Il tuo account è già collegato.")
    RichiestaAccesso.objects.filter(
        utente=utente, tipo=Tipo.COLLEGAMENTO, stato=Stato.APERTA
    ).delete()
    RichiestaAccesso.objects.create(
        tipo=Tipo.COLLEGAMENTO,
        utente=utente,
        codice_socio=codice_socio,
        email_accesso=utente.email,
        capo=Capo.objects.attivi().filter(codici__codice=codice_socio).first(),
    )
    _avvisa_segreteria()


def _avvisa_segreteria() -> None:
    avvisa(
        inviti.segreteria(),
        Avviso(
            "Richieste di accesso da controllare",
            "C'è almeno una nuova richiesta di accesso a Timone.",
            url=reverse("accounts:richieste"),
            modello="richieste_da_controllare",
        ),
    )


@transaction.atomic
def verifica_ricevute() -> int:
    """Tiene le richieste con codice ed email giusti ed elimina le altre. Restituisce le nuove."""
    nuove = 0
    for richiesta in RichiestaAccesso.objects.select_for_update(skip_locked=True).filter(
        stato=Stato.RICEVUTA
    ):
        capo = (
            Capo.objects.attivi()
            .filter(codici__codice=richiesta.codice_socio)
            .filter(email__iexact=richiesta.email_dichiarata)
            .first()
        )
        ripetuta = capo and RichiestaAccesso.objects.filter(
            tipo=Tipo.ACCESSO,
            stato=Stato.APERTA,
            capo=capo,
            email_accesso=richiesta.email_accesso,
        )
        if capo is None or (ripetuta and ripetuta.exists()):
            richiesta.delete()
            continue
        richiesta.capo, richiesta.stato = capo, Stato.APERTA
        richiesta.save()
        nuove += 1
    if nuove:
        _avvisa_segreteria()
    return nuove


@dataclass(frozen=True)
class Controllo:
    """Ciò che la segreteria deve notare prima di decidere."""

    account: User | None  # il capo ha già un account
    email_usata: bool  # va cambiata prima di approvare
    email_diversa: bool  # non è quella di BuonaStrada


def controlla(richiesta: RichiestaAccesso) -> Controllo:
    capo = richiesta.capo
    account = User.objects.filter(capo=capo).first() if capo else None
    if richiesta.tipo == Tipo.COLLEGAMENTO:
        return Controllo(
            account, False, bool(capo and capo.email.lower() != richiesta.email_accesso.lower())
        )
    altro = User.objects.filter(email__iexact=richiesta.email_accesso).first()
    return Controllo(
        account,
        bool(altro and (altro.is_superuser or altro.capo_id not in (None, richiesta.capo_id))),
        bool(capo and capo.email.lower() != richiesta.email_accesso.lower()),
    )


def _blocca(richiesta: RichiestaAccesso, stato: str) -> RichiestaAccesso:
    bloccata = RichiestaAccesso.objects.select_for_update().get(pk=richiesta.pk)
    if bloccata.stato != stato:
        raise ValidationError("La richiesta è già stata gestita da un'altra persona.")
    return bloccata


def _decidi(richiesta: RichiestaAccesso, stato: str, da: Any, motivo: str = "") -> None:
    richiesta.stato, richiesta.motivo = stato, motivo
    richiesta.decisa_da, richiesta.decisa_il = da, timezone.now()
    richiesta.save()
    registra(f"richiesta.{stato.lower()}", richiesta, utente=da, descrizione=motivo)


@transaction.atomic
def approva(richiesta: RichiestaAccesso, *, email: str = "", sposta: bool = False, da: Any) -> None:
    """Pre-registra il capo e fa partire l'invito, oppure collega l'account che l'ha chiesto."""
    richiesta = _blocca(richiesta, Stato.APERTA)
    if richiesta.capo is None:
        raise ValidationError("Il codice socio non corrisponde a nessun capo attivo.")
    if richiesta.tipo == Tipo.COLLEGAMENTO:
        assert richiesta.utente is not None
        collegamenti.collega(richiesta.utente, richiesta.capo, da=da, sposta=sposta)
        _decidi(richiesta, Stato.APPROVATA, da)
        avvisa(
            [richiesta.utente],
            Avviso(
                "Account collegato",
                "La segreteria ha collegato il tuo account al codice socio.",
                url="/",
            ),
        )
        return
    richiesta.email_accesso = (email or richiesta.email_accesso).lower()
    if not richiesta.email_accesso:
        raise ValidationError("Indica l'email di accesso.")
    if not richiesta.capo.attivo or richiesta.capo.anonimizzato_il:
        raise ValidationError("Il capo non è più attivo.")
    try:
        accesso = inviti.assicura_accesso(richiesta.capo, richiesta.email_accesso, richiesto_da=da)
    except inviti.EmailGiaUsata:
        raise ValidationError(
            "Questa email è già di un altro account: indicane una diversa."
        ) from None
    if not accesso.nuovo:
        raise ValidationError(
            "Il capo ha già un account: dalla sua scheda puoi rimandare l'invito o correggere "
            "l'email. Poi rifiuta questa richiesta."
        )
    richiesta.utente = accesso.utente
    _decidi(richiesta, Stato.APPROVATA, da)


@transaction.atomic
def rifiuta(richiesta: RichiestaAccesso, motivo: str, *, da: Any) -> None:
    """Il motivo va all'email di BuonaStrada, non a quella scritta da chi ha fatto la richiesta."""
    richiesta = _blocca(richiesta, Stato.APERTA)
    if not (motivo := motivo.strip()):
        raise ValidationError("Scrivi il motivo del rifiuto.")
    _decidi(richiesta, Stato.RIFIUTATA, da, motivo)
    capo = richiesta.capo
    if richiesta.tipo == Tipo.ACCESSO and capo and capo.email:
        posta.invia_dopo_il_commit(
            "richiesta_rifiutata", capo.email, {"nome": capo.nome, "motivo": motivo}
        )
        return
    interessato = (
        richiesta.utente if richiesta.tipo == Tipo.COLLEGAMENTO else richiesta.richiesto_da
    )
    titolo = (
        "Collegamento non approvato"
        if richiesta.tipo == Tipo.COLLEGAMENTO
        else "Delega non possibile"
    )
    avvisa([interessato], Avviso(titolo, f"La segreteria ha risposto: {motivo}", url="/"))


@transaction.atomic
def annulla(richiesta: RichiestaAccesso, *, da: Any) -> None:
    """Approvazione sbagliata, prima del primo accesso: revoca l'invito e libera il capo."""
    richiesta = _blocca(richiesta, Stato.APPROVATA)
    utente = richiesta.utente
    if richiesta.tipo == Tipo.COLLEGAMENTO or utente is None or not inviti.mai_entrato(utente):
        raise ValidationError("La persona è già entrata: usa la scheda del suo account.")
    if utente.ruoli.anche_sospesi().exclude(origine="INCARICO").exists():
        raise ValidationError("L'account ha dei ruoli assegnati: toglili prima di annullare.")
    if not puo_gestire(da, utente):
        raise ValidationError("Questo account lo può cambiare solo un amministratore.")
    inviti.revoca(utente, revocato_da=da)
    if utente.capo_id:
        collegamenti.scollega(utente, da=da)
    _decidi(richiesta, Stato.ANNULLATA, da)
