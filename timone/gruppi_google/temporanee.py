"""Liste temporanee di Esploratori e Guide (D-72): file della segreteria, scadenza, distruzione."""

import calendar
import datetime
import logging
import uuid
from typing import Any

from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.db import transaction
from django.utils import timezone

from timone.core import configurazione
from timone.core.storico import registra

from . import client
from .aggiornamento import (
    RIPROVA_DOPO,
    avvisa_segreteria,
    chiedi_aggiornamento,
    lascia_turno,
    prendi_turno,
    rinnova_turno,
)
from .client import ErroreGoogle
from .models import FileRagazzi, ListaDistrutta, MailingList, RagazzoInLista
from .ragazzi_xlsx import Lettura, leggi
from .services import bloccata, richiedi_segreteria

log = logging.getLogger("timone.gruppi_google")

CARTELLA = "mailing_list"
DURATA_ANTEPRIMA = datetime.timedelta(days=1)
# Un file appena salvato può non avere ancora la sua riga nel database
ATTESA_ORFANI = datetime.timedelta(hours=1)


def data_distruzione(chiusura: datetime.date) -> datetime.date:
    """Lo stesso giorno del mese dopo, o l'ultimo se quel mese è più corto."""
    anno, mese = (chiusura.year + chiusura.month // 12, chiusura.month % 12 + 1)
    return datetime.date(anno, mese, min(chiusura.day, calendar.monthrange(anno, mese)[1]))


def _modificabile(lista: MailingList) -> MailingList:
    lista = bloccata(lista)
    if not lista.temporanea:
        raise ValidationError("Non è una lista temporanea.")
    if lista.in_distruzione_dal:
        raise ValidationError("La lista è in fase di distruzione.")
    return lista


# --- Il file della segreteria ------------------------------------------------------


@transaction.atomic
def carica(lista: MailingList, contenuto: bytes, *, utente: Any) -> FileRagazzi:
    """L'anteprima. Solleva `FileNonValido` se il file non è il modello."""
    richiedi_segreteria(utente)
    lista = _modificabile(lista)
    leggi(contenuto)
    _elimina(list(lista.file.filter(confermato_il__isnull=True)))
    # Il nome originale non si conserva: può contenere dati personali
    return FileRagazzi.objects.create(
        lista=lista,
        file=ContentFile(contenuto, name=f"{uuid.uuid4().hex}.xlsx"),
        caricato_da=utente,
    )


def rileggi(caricato: FileRagazzi) -> Lettura:
    with caricato.file.open("rb") as file:
        return leggi(file.read())


@transaction.atomic
def conferma(caricato: FileRagazzi, *, utente: Any) -> int:
    """Tutto o niente: il file sostituisce chi c'era. Restituisce quanti sono."""
    richiedi_segreteria(utente)
    lista = _modificabile(caricato.lista)
    caricato = FileRagazzi.objects.select_for_update().get(pk=caricato.pk)
    if caricato.confermato_il:
        raise ValidationError("Questo file è già stato confermato.")
    righe = rileggi(caricato).righe
    if not righe:
        raise ValidationError("Nel file non c'è nessuna riga da caricare.")
    lista.ragazzi.exclude(codice_socio__in=[r.codice_socio for r in righe]).delete()
    for riga in righe:
        RagazzoInLista.objects.update_or_create(
            lista=lista, codice_socio=riga.codice_socio, defaults=riga.dati
        )
    _elimina(list(lista.file.exclude(pk=caricato.pk)))
    caricato.confermato_il = timezone.now()
    caricato.save()
    registra("mailing_list.file_confermato", lista, utente=utente, membri=len(righe))
    chiedi_aggiornamento(lista)
    return len(righe)


@transaction.atomic
def annulla(caricato: FileRagazzi, *, utente: Any) -> None:
    richiedi_segreteria(utente)
    if caricato.confermato_il:
        raise ValidationError("Questo file è già stato confermato.")
    _elimina([caricato])


def _elimina(caricati: list[FileRagazzi]) -> None:
    """Le righe subito, i file dopo la conferma della transazione. Se qualcosa va storto ci pensa
    `elimina_file_orfani`."""
    for caricato in caricati:
        archivio, nome = caricato.file.storage, caricato.file.name
        caricato.delete()
        transaction.on_commit(lambda a=archivio, n=nome: a.delete(n), robust=True)  # type: ignore[misc]


# --- Date ----------------------------------------------------------------------------


@transaction.atomic
def sposta_chiusura(lista: MailingList, nuova: datetime.date, *, utente: Any) -> None:
    richiedi_segreteria(utente)
    lista = _modificabile(lista)
    precedente = lista.data_chiusura
    assert precedente is not None
    if nuova <= precedente or nuova <= timezone.localdate():
        raise ValidationError("La data di chiusura si può solo spostare in avanti.")
    lista.data_chiusura, lista.scadenza_avvisata_il = nuova, None
    lista.save(update_fields=["data_chiusura", "scadenza_avvisata_il"])
    registra(
        "mailing_list.chiusura_spostata",
        lista,
        utente=utente,
        da=precedente.isoformat(),
        a=nuova.isoformat(),
    )


# --- Lavori periodici -------------------------------------------------------------------


def avvisa_scadenze() -> None:
    """Il giorno della chiusura la segreteria viene avvisata. La lista continua a funzionare."""
    scadute = MailingList.objects.filter(
        evento__isnull=False,
        data_chiusura__lte=timezone.localdate(),
        scadenza_avvisata_il__isnull=True,
        in_distruzione_dal__isnull=True,
    )
    for lista in scadute:
        assert lista.data_chiusura is not None
        with transaction.atomic():
            MailingList.objects.filter(pk=lista.pk).update(scadenza_avvisata_il=timezone.now())
            avvisa_segreteria(
                f"La mailing list «{lista.nome}» è scaduta",
                f"Il {data_distruzione(lista.data_chiusura):%d/%m/%Y} si distruggono il gruppo su "
                "Google e tutti i dati. Se serve ancora, sposta in avanti la data di chiusura.",
                lista,
            )


def distruggi_scadute() -> None:
    """Un mese dopo la chiusura. Se Google non risponde si riprova, e nulla risulta distrutto."""
    adesso = timezone.now()
    da_fare = [
        lista
        for lista in MailingList.objects.filter(evento__isnull=False).order_by("data_chiusura")
        if (
            lista.riprova_dal is None or lista.riprova_dal <= adesso or not lista.in_distruzione_dal
        )
        and lista.data_chiusura is not None
        and data_distruzione(lista.data_chiusura) <= timezone.localdate()
    ]
    if not da_fare or (turno := prendi_turno()) is None:
        return
    try:
        for lista in da_fare:
            if not rinnova_turno(turno):
                return
            _distruggi(lista)
    finally:
        lascia_turno(turno)


def _distruggi(lista: MailingList) -> None:
    with transaction.atomic():
        lista = bloccata(lista)
        # La segreteria può aver spostato la data nel frattempo
        assert lista.data_chiusura is not None
        if data_distruzione(lista.data_chiusura) > timezone.localdate():
            return
        if lista.in_distruzione_dal is None:
            lista.in_distruzione_dal, lista.accesa = timezone.now(), False
            lista.da_riconfermare, lista.avvisata_il = False, None
            lista.save()
    try:
        _elimina_gruppo(lista)
        for caricato in lista.file.all():
            caricato.file.storage.delete(caricato.file.name)
    except Exception as errore:
        problema = (
            str(errore)
            if isinstance(errore, ErroreGoogle)
            else "Distruzione interrotta da un errore imprevisto."
        )
        log.error("Mailing list %s: distruzione da ripetere (%s)", lista.pk, type(errore).__name__)
        with transaction.atomic():
            MailingList.objects.filter(pk=lista.pk).update(
                problema=problema,
                riprova_dal=timezone.now() + RIPROVA_DOPO,
                avvisata_il=lista.avvisata_il or timezone.now(),
            )
            if lista.avvisata_il is None:
                avvisa_segreteria(
                    f"La mailing list «{lista.nome}» non è ancora distrutta",
                    f"{problema} Timone riproverà da solo.",
                    lista,
                )
        return
    with transaction.atomic():
        lista = bloccata(lista)
        assert lista.data_chiusura is not None
        registro = ListaDistrutta.objects.create(
            nome=lista.nome,
            evento=str(lista.evento),
            creata_il=lista.creata_il,
            data_chiusura=lista.data_chiusura,
            membri=lista.ragazzi.count(),
        )
        registra("mailing_list.distrutta", registro, nome=registro.nome, membri=registro.membri)
        lista.delete()


def _elimina_gruppo(lista: MailingList) -> None:
    """Solo il gruppo creato da Timone, riconosciuto dall'id o dal segno nella descrizione."""
    if lista.mai_accesa:
        return
    if not client.configurato():
        raise ErroreGoogle("Timone non è collegato a Google: il gruppo non si può eliminare.")
    google = client.ClientGruppi(configurazione.gruppi_dominio())
    if lista.gruppo_id:
        gruppo = google.cerca(lista.gruppo_id)[0]
    else:
        # Creato senza che la risposta arrivasse: può esserci lo stesso
        gruppo = google.cerca(lista.indirizzo)[0]
        if gruppo is not None and lista.segno not in gruppo.descrizione:
            gruppo = None
    if gruppo is not None:
        google.elimina(gruppo.id)


def scarta_file_vecchi() -> None:
    """I file mai confermati dopo un giorno, e quelli rimasti senza una riga nel database."""
    vecchi = FileRagazzi.objects.filter(
        confermato_il__isnull=True, caricato_il__lt=timezone.now() - DURATA_ANTEPRIMA
    )
    with transaction.atomic():
        _elimina(list(vecchi))
    elimina_file_orfani()


def elimina_file_orfani() -> None:
    archivio = FileRagazzi._meta.get_field("file").storage
    try:
        _, nomi = archivio.listdir(CARTELLA)
    except FileNotFoundError:
        return
    conosciuti = set(FileRagazzi.objects.values_list("file", flat=True))
    limite = timezone.now() - ATTESA_ORFANI
    for nome in nomi:
        percorso = f"{CARTELLA}/{nome}"
        if percorso not in conosciuti and archivio.get_modified_time(percorso) < limite:
            archivio.delete(percorso)


def sposta_evento(origine: Any, destinazione: Any, utente: Any) -> None:
    """Chiamata dal modulo degli eventi quando ne unisce due."""
    MailingList.objects.filter(evento=origine).update(evento=destinazione)
