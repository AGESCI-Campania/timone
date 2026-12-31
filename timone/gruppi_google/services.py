"""Le azioni della segreteria sulle mailing list (D-57…D-61, D-73). Permessi compresi.

Qui non si scrive mai su Google: si legge per l'anteprima, e il resto lo fa lo scheduler.
"""

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Count, Q, QuerySet
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac

from timone.accounts.permessi import e_redazione, e_segreteria
from timone.core import configurazione
from timone.core.storico import registra
from timone.pubblici.models import Destinatari

from . import client
from .aggiornamento import chiedi_aggiornamento, mancanze
from .client import MEMBER, OWNER, ErroreGoogle, Gruppo, IndirizzoOccupato, Membro
from .membri import (
    Attesi,
    Atteso,
    Confronto,
    canonico,
    chiave,
    esclusi_aperti,
    in_anagrafica,
    membri_attesi,
    proprietario,
    segna_escluso,
)
from .models import Escluso, Iscritto, MailingList
from .profili import DESCRIZIONI, diverse

# Prefisso per tipo (D-73): uno per i Rover e le Scolte, uno per le liste temporanee
PREFISSI = {
    Destinatari.CAPI: ("zona-", "gruppo-", "incarico-", "capi-"),
    Destinatari.RS: ("rs-",),
}
PREFISSO_TEMPORANEE = ("eg-",)
_NOME_VALIDO = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)+")
_NOME_MASSIMO = 60


# --- Permessi --------------------------------------------------------------------


def vede_liste(utente: Any) -> bool:
    """La redazione vede solo nomi e numeri, senza poter cambiare nulla (§ 8, D-73)."""
    return e_segreteria(utente) or e_redazione(utente)


def visibili(utente: Any) -> QuerySet[MailingList]:
    if not vede_liste(utente):
        return MailingList.objects.none()
    return MailingList.objects.select_related("pubblico", "evento").annotate(
        quanti=Count("iscritti", filter=Q(iscritti__rifiutato=False))
    )


def richiedi_segreteria(utente: Any) -> None:
    """Le liste e i loro membri sono solo della segreteria e dell'amministratore (D-57)."""
    if not e_segreteria(utente):
        raise PermissionDenied


def bloccata(lista: MailingList) -> MailingList:
    """La riga riletta e bloccata, da usare in una transazione."""
    return MailingList.objects.select_for_update(of=("self",)).get(pk=lista.pk)


# --- Creare e cambiare -------------------------------------------------------------


def prefissi(lista: MailingList) -> tuple[str, ...]:
    if lista.temporanea or lista.pubblico is None:
        return PREFISSO_TEMPORANEE
    return PREFISSI[Destinatari(lista.pubblico.destinatari)]


def completa_indirizzo(nome: str) -> str:
    """Dal nome scritto dalla segreteria, con o senza dominio."""
    nome = nome.strip().lower()
    return nome if "@" in nome else f"{nome}@{configurazione.gruppi_dominio()}"


def _controlla(lista: MailingList) -> None:
    nome, _, dominio = lista.indirizzo.partition("@")
    if dominio != configurazione.gruppi_dominio():
        raise ValidationError(
            f"L'indirizzo deve essere del dominio {configurazione.gruppi_dominio()}."
        )
    if lista.indirizzo == proprietario():
        raise ValidationError("È la casella proprietaria delle mailing list: scegline un altro.")
    if not lista.adottata:
        if len(nome) > _NOME_MASSIMO or not _NOME_VALIDO.fullmatch(nome):
            raise ValidationError(
                "Nell'indirizzo si usano solo lettere minuscole senza accenti, cifre e trattini, "
                f"fino a {_NOME_MASSIMO} caratteri."
            )
        if not nome.startswith(prefissi(lista)):
            raise ValidationError(f"L'indirizzo deve cominciare con: {', '.join(prefissi(lista))}")
    if lista.minori and lista.profilo != MailingList.Profilo.AVVISI:
        raise ValidationError("Le liste con minorenni possono avere solo il profilo «avvisi».")
    if MailingList.objects.exclude(pk=lista.pk).filter(indirizzo=lista.indirizzo).exists():
        raise ValidationError("L'indirizzo è già di un'altra mailing list.")
    if MailingList.objects.exclude(pk=lista.pk).filter(nome=lista.nome).exists():
        raise ValidationError("C'è già una mailing list con questo nome.")


@transaction.atomic
def crea(lista: MailingList, *, utente: Any) -> MailingList:
    richiedi_segreteria(utente)
    if lista.temporanea:
        if lista.data_chiusura is None or lista.data_chiusura <= timezone.localdate():
            raise ValidationError("La data di chiusura deve essere futura.")
    elif lista.pubblico is None:
        raise ValidationError("Scegli il pubblico della lista.")
    _controlla(lista)
    lista.gestisce_impostazioni = not lista.adottata
    lista.creata_da = utente
    lista.save()
    registra(
        "mailing_list.creata",
        lista,
        utente=utente,
        nome=lista.nome,
        profilo=lista.profilo,
        adottata=lista.adottata,
        temporanea=lista.temporanea,
    )
    return lista


@transaction.atomic
def modifica(
    lista: MailingList, *, nome: str, indirizzo: str, profilo: str, pubblico: Any, utente: Any
) -> MailingList:
    richiedi_segreteria(utente)
    lista = bloccata(lista)
    _non_in_distruzione(lista)
    if indirizzo != lista.indirizzo and not lista.mai_accesa:
        raise ValidationError("L'indirizzo si cambia solo prima di creare il gruppo.")
    if lista.pubblico is not None and pubblico != lista.pubblico:
        if pubblico is None:
            raise ValidationError("Scegli il pubblico della lista.")
        if pubblico.destinatari != lista.pubblico.destinatari and not lista.mai_accesa:
            raise ValidationError("Una lista di capi non può diventare di Rover e Scolte.")
        lista.pubblico = pubblico
    cambia_profilo = profilo != lista.profilo
    lista.nome, lista.indirizzo, lista.profilo = nome, indirizzo, profilo
    _controlla(lista)
    lista.save()
    registra(
        "mailing_list.modificata",
        lista,
        utente=utente,
        nome=nome,
        profilo=profilo,
        pubblico=lista.pubblico_id,
    )
    chiedi_aggiornamento(lista, completo=cambia_profilo)
    return lista


def _non_in_distruzione(lista: MailingList) -> None:
    if lista.in_distruzione_dal:
        raise ValidationError("La lista è in fase di distruzione.")


@transaction.atomic
def rimuovi(lista: MailingList, *, utente: Any) -> None:
    """Timone smette di occuparsene. Il gruppo, se c'è, resta su Google (D-60)."""
    richiedi_segreteria(utente)
    lista = bloccata(lista)
    if lista.accesa:
        raise ValidationError("Prima spegni la lista.")
    if lista.temporanea and not lista.mai_accesa:
        raise ValidationError(
            "Una lista temporanea si distrugge da sola, con il suo gruppo, un mese dopo la chiusura."
        )
    registra("mailing_list.rimossa", lista, utente=utente, nome=lista.nome)
    # Il file dei ragazzi, senza più una riga che lo indichi, lo elimina lo scheduler al primo giro
    lista.delete()


# --- Anteprima e accensione ----------------------------------------------------------

NUOVO, INCERTO, OCCUPATO = "NUOVO", "INCERTO", "OCCUPATO"
ESISTE, SPARITO, ASSENTE = "ESISTE", "SPARITO", "ASSENTE"


@dataclass
class Anteprima:
    """Che cosa succederebbe confermando. Letta da Google, senza scrivere nulla."""

    lista: MailingList
    stato: str
    gruppo: Gruppo | None
    attesi: Attesi
    confronto: Confronto
    # Righe da prendere in gestione adottando il gruppo
    da_gestire: list[Iscritto] = field(default_factory=list)
    impostazioni: list[str] = field(default_factory=list)  # quelle che cambierebbero
    proprietario_nuovo: bool = False
    persone: dict[str, list[Any]] = field(default_factory=dict)
    firma: str = ""

    @property
    def confermabile(self) -> bool:
        return self.stato not in (OCCUPATO, ASSENTE)

    @property
    def entrano(self) -> list[Atteso]:
        return self.confronto.entrano

    def _chi(self, righe: Sequence[Iscritto]) -> list[tuple[str, str]]:
        elenco = []
        for riga in righe:
            persone = self.persone.get(canonico(riga.indirizzo), [])
            nomi = ", ".join(p.nome_completo for p in persone) or "Persona non in archivio"
            elenco.append((nomi, riga.indirizzo))
        return elenco

    @property
    def escono(self) -> list[tuple[str, str]]:
        return self._chi([riga for riga, _ in self.confronto.escono])

    @property
    def usciti_da_soli(self) -> list[tuple[str, str]]:
        return self._chi(self.confronto.usciti_da_soli)

    @property
    def conferma(self) -> dict[str, list]:
        return {
            "escono": sorted(self.confronto.id_in_uscita),
            "spariti": sorted(i for i in self.confronto.id_spariti if i is not None),
        }


def _trova_gruppo(lista: MailingList, google: client.ClientGruppi) -> tuple[Gruppo | None, str]:
    if lista.gruppo_id:
        gruppo = google.cerca(lista.gruppo_id)[0]
        if gruppo is not None:
            return gruppo, ESISTE
    trovato, certo = google.cerca(lista.indirizzo)
    if lista.adottata:
        return (trovato, ESISTE) if trovato is not None else (None, ASSENTE)
    if trovato is None:
        if lista.gruppo_id:
            return None, SPARITO
        return None, NUOVO if certo else INCERTO
    if lista.segno and lista.segno in trovato.descrizione:
        return trovato, ESISTE
    return None, OCCUPATO


def anteprima(lista: MailingList, *, utente: Any) -> Anteprima:
    richiedi_segreteria(utente)
    problemi = mancanze()
    if problemi:
        raise ValidationError(problemi)
    _non_in_distruzione(lista)
    _controlla(lista)
    google = client.ClientGruppi(configurazione.gruppi_dominio(), client.ATTESE_BREVI)
    gruppo, stato = _trova_gruppo(lista, google)
    membri: list[Membro] = google.membri(gruppo.id) if gruppo else []
    # Con un gruppo diverso da quello di prima i vecchi iscritti non valgono più
    stesso = gruppo is not None and gruppo.id == lista.gruppo_id
    righe = list(lista.iscritti.all()) if stesso or (gruppo and not lista.adottata) else []
    da_gestire: list[Iscritto] = []
    if gruppo is not None and lista.adottata and not stesso:
        # Chi è in anagrafica passa sotto la gestione di Timone; gli altri non si toccano (D-60)
        conosciuti = in_anagrafica(lista, [m.indirizzo for m in membri if m.indirizzo])
        da_gestire = [
            Iscritto(lista=lista, indirizzo=m.indirizzo, google_id=m.id)
            for m in membri
            if m.ruolo == MEMBER and m.indirizzo and canonico(m.indirizzo) in conosciuti
        ]
        righe = da_gestire
    attesi = membri_attesi(lista)
    confronto = Confronto(attesi, righe, membri)
    vista = Anteprima(lista, stato, gruppo, attesi, confronto, da_gestire)
    if gruppo is not None and lista.adottata and not lista.gestisce_impostazioni:
        vista.impostazioni = [
            DESCRIZIONI[campo] for campo in diverse(lista, google.impostazioni(gruppo.indirizzo))
        ]
    if gruppo is not None:
        vista.proprietario_nuovo = not any(
            m.ruolo == OWNER and canonico(m.indirizzo) == canonico(proprietario()) for m in membri
        )
    vista.persone = in_anagrafica(
        lista, [r.indirizzo for r in (*(r for r, _ in confronto.escono), *confronto.usciti_da_soli)]
    )
    vista.firma = _firma(vista)
    return vista


def _firma(vista: Anteprima) -> str:
    """Riassume ciò che si è visto: se cambia qualcosa la conferma non vale più."""
    lista = vista.lista
    contenuto = [
        lista.pk,
        lista.indirizzo,
        lista.profilo,
        vista.stato,
        vista.gruppo.id if vista.gruppo else "",
        sorted(a.indirizzo for a in vista.attesi.membri),
        sorted(a.indirizzo for a in vista.entrano),
        sorted(vista.confronto.id_in_uscita),
        sorted(r.indirizzo for r in vista.confronto.usciti_da_soli),
        sorted(vista.impostazioni),
        proprietario(),
    ]
    return salted_hmac(
        "gruppi_google.anteprima", json.dumps(contenuto), algorithm="sha256"
    ).hexdigest()


def accendi(
    lista: MailingList, firma: str, *, utente: Any, cambia_impostazioni: bool = False
) -> None:
    """Accende la lista, la riaccende o conferma un aggiornamento fermo. Vale solo per l'elenco che
    si è visto (D-60). Su Google scrive poi lo scheduler."""
    vista = anteprima(lista, utente=utente)
    if not constant_time_compare(vista.firma, firma):
        raise ValidationError("Nel frattempo l'elenco è cambiato: ricontrollalo e conferma.")
    if vista.stato == OCCUPATO:
        raise ValidationError(str(IndirizzoOccupato()))
    if vista.stato == ASSENTE:
        raise ValidationError("Su Google non c'è un gruppo con questo indirizzo.")
    with transaction.atomic():
        lista = bloccata(lista)
        _non_in_distruzione(lista)
        if lista.accesa and not lista.da_riconfermare:
            raise ValidationError("La lista è già accesa.")
        gestisce = lista.gestisce_impostazioni or cambia_impostazioni
        if lista.minori and not gestisce:
            raise ValidationError(
                "Una lista con minorenni deve avere le impostazioni del profilo «avvisi»: "
                "conferma anche il cambio delle impostazioni."
            )
        gruppo_id = vista.gruppo.id if vista.gruppo else ""
        if gruppo_id != lista.gruppo_id:
            if lista.gruppo_id or not gruppo_id or lista.adottata:
                lista.iscritti.all().delete()
            if lista.gruppo_id and not gruppo_id:
                lista.segno = ""  # il gruppo di prima non c'è più: ne nasce uno nuovo
            lista.impostazioni_applicate_il = None
            Iscritto.objects.bulk_create(vista.da_gestire)
        lista.gruppo_id = gruppo_id
        lista.gestisce_impostazioni = gestisce
        if not lista.accesa:
            lista.accesa, lista.accesa_il = True, timezone.now()
        lista.conferma = vista.conferma
        lista.da_riconfermare = False
        lista.problema = ""
        lista.avvisata_il = lista.controllata_il = lista.riprova_dal = None
        lista.in_attesa_dal = timezone.now()
        lista.save()
        registra(
            "mailing_list.confermata",
            lista,
            utente=utente,
            nome=lista.nome,
            entrano=len(vista.entrano),
            escono=len(vista.escono),
            impostazioni=gestisce,
        )


@transaction.atomic
def spegni(lista: MailingList, *, utente: Any) -> None:
    """Ferma gli aggiornamenti. Il gruppo resta su Google com'è."""
    richiedi_segreteria(utente)
    lista = bloccata(lista)
    if not lista.accesa:
        raise ValidationError("La lista è già spenta.")
    lista.accesa = lista.da_riconfermare = False
    lista.problema = ""
    lista.conferma = lista.in_attesa_dal = lista.riprova_dal = lista.avvisata_il = None
    lista.save()
    registra("mailing_list.spenta", lista, utente=utente, nome=lista.nome)


def aggiorna_adesso(lista: MailingList, *, utente: Any) -> None:
    richiedi_segreteria(utente)
    if problemi := mancanze():
        raise ValidationError(problemi)
    if not lista.accesa:
        raise ValidationError("La lista è spenta.")
    chiedi_aggiornamento(lista, completo=True)


def controlla_collegamento(*, utente: Any) -> list[str]:
    """Che cosa manca per parlare con Google, in sola lettura."""
    richiedi_segreteria(utente)
    problemi = mancanze()
    if client.configurato():
        google = client.ClientGruppi(configurazione.gruppi_dominio(), client.ATTESE_BREVI)
        try:
            problemi += google.controlla()
        except ErroreGoogle as errore:
            problemi.append(str(errore))
    return problemi


# --- Esclusi --------------------------------------------------------------------------


@transaction.atomic
def escludi(lista: MailingList, tipo: str, numero: int, *, utente: Any) -> None:
    """La persona e il suo indirizzo restano fuori finché non vengono riammessi."""
    richiedi_segreteria(utente)
    lista = bloccata(lista)
    for atteso in membri_attesi(lista).membri:
        for persona in atteso.persone:
            if chiave(persona) == (tipo, numero):
                segna_escluso(lista, atteso.indirizzo, [persona], Escluso.Motivo.SEGRETERIA, utente)
                registra("mailing_list.escluso", lista, utente=utente, nome=lista.nome)
                chiedi_aggiornamento(lista)
                return
    raise ValidationError("La persona non fa parte della lista.")


@transaction.atomic
def riammetti(lista: MailingList, escluso_id: int, *, utente: Any) -> None:
    richiedi_segreteria(utente)
    lista = bloccata(lista)
    aperti = lista.esclusi.filter(riammesso_il__isnull=True)
    riga = aperti.filter(pk=escluso_id).first()
    if riga is None:
        raise ValidationError("La persona non è fra gli esclusi.")
    stessa = Q(impronta=riga.impronta)
    for campo in ("capo_id", "giovane_id", "ragazzo_id"):
        if (valore := getattr(riga, campo)) is not None:
            stessa |= Q(**{campo: valore})
    aperti.filter(stessa).update(riammesso_il=timezone.now(), riammesso_da=utente)
    registra("mailing_list.riammesso", lista, utente=utente, nome=lista.nome)
    chiedi_aggiornamento(lista)


# --- Letture per le pagine ---------------------------------------------------------------


@dataclass(frozen=True)
class RigaMembro:
    persona: Any
    indirizzo: str
    stato: str
    tipo: str


def righe_membri(lista: MailingList, *, utente: Any) -> tuple[list[RigaMembro], list[Any]]:
    """Chi c'è nella lista e chi non ha un'email. Solo per segreteria e amministratore."""
    richiedi_segreteria(utente)
    righe = {canonico(r.indirizzo): r for r in lista.iscritti.all()}

    def stato(atteso: Atteso) -> str:
        riga = righe.get(canonico(atteso.indirizzo))
        if riga is None:
            return "Da aggiungere"
        return "Rifiutato da Google" if riga.rifiutato else "Iscritto"

    attesi = membri_attesi(lista)
    elenco = [
        RigaMembro(persona, atteso.indirizzo, stato(atteso), chiave(persona)[0])
        for atteso in attesi.membri
        for persona in atteso.persone
    ]
    elenco.sort(key=lambda r: (r.persona.cognome.lower(), r.persona.nome.lower(), r.persona.pk))
    return elenco, attesi.senza_email


def esclusi(lista: MailingList, *, utente: Any) -> list[Escluso]:
    richiedi_segreteria(utente)
    return list(esclusi_aperti(lista))


def usa_il_pubblico(pubblico: Any) -> bool:
    """Un pubblico di una mailing list lo cambia solo la segreteria (D-57)."""
    return MailingList.objects.filter(pubblico=pubblico).exists()
