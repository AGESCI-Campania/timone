"""Compilare una nota in bozza (D-17, D-20, D-21, D-22): testata, righe, giustificativi, IBAN.

Ogni funzione blocca la riga della nota e controlla permessi e stato: un invio contemporaneo o un
doppio clic trovano lo stato nuovo. Le chiamate a OpenRouteService si fanno prima di bloccare.
"""

import datetime
from decimal import Decimal
from functools import partial
from typing import Any

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from timone.core.storico import registra

from . import chilometri, giustificativi, iban, openrouteservice
from .interfacce import Persona, piattaforma
from .models import (
    Allegato,
    CategoriaSpesa,
    Localita,
    NotaSpese,
    Passeggero,
    ProfiloPagamento,
    RigaSpesa,
    Stato,
)
from .visibilita import e_beneficiario

Calcolo = CategoriaSpesa.Calcolo


def agisce_come_titolare(utente: Any, nota: NotaSpese) -> bool:
    """Il beneficiario; la segreteria solo sulle note che ha compilato per altri."""
    return e_beneficiario(utente, nota) or (nota.per_conto and piattaforma().e_segreteria(utente))


def richiedi_titolare(utente: Any, nota: NotaSpese) -> None:
    if not agisce_come_titolare(utente, nota):
        raise PermissionDenied


def richiedi_segreteria(utente: Any) -> None:
    if not piattaforma().e_segreteria(utente):
        raise PermissionDenied


def blocca(nota: NotaSpese) -> NotaSpese:
    """La nota riletta e bloccata fino alla fine della transazione."""
    return NotaSpese.objects.select_for_update(of=("self",)).get(pk=nota.pk)


def _bozza(nota: NotaSpese, utente: Any) -> NotaSpese:
    richiedi_titolare(utente, nota)
    nota = blocca(nota)
    if nota.stato != Stato.BOZZA:
        raise ValidationError("La nota non è più in bozza: non si può modificare.")
    return nota


# --- Testata ------------------------------------------------------------------------------


def _campi_persona(persona: Persona) -> dict[str, int]:
    tipo, _, pk = persona.chiave.partition("-")
    return {f"{tipo}_id": int(pk)}


def _blocca_evento(evento: Any) -> None:
    """Prima della nota, come l'unione degli eventi: chi arriva dopo non resta su quello unito."""
    if piattaforma().eventi().select_for_update().filter(pk=evento.pk).first() is None:
        raise ValidationError("Questo evento è stato unito a un altro: sceglilo di nuovo.")


@transaction.atomic
def crea_nota(
    utente: Any, *, evento: Any, incarico: str, centro: Any = None, persona: Persona | None = None
) -> NotaSpese:
    """Per sé stessi, o per `persona` se a compilare è la segreteria."""
    p = piattaforma()
    capo = p.capo_id(utente)
    per_conto = persona is not None and persona.chiave != f"capo-{capo}"
    if per_conto:
        richiedi_segreteria(utente)
    elif capo is None:
        raise PermissionDenied
    _blocca_evento(evento)
    campi: dict[str, Any] = _campi_persona(persona) if persona else {"capo_id": capo}
    nota = NotaSpese(
        **campi,
        evento=evento,
        incarico=incarico,
        centro=centro,
        creata_da=utente,
        per_conto=per_conto,
        gruppo=p.gruppo(campi["capo_id"]) if campi.get("capo_id") else "",
    )
    profilo = ProfiloPagamento.objects.filter(**campi).first()
    if profilo:
        nota.iban_cifrato, nota.intestatario = profilo.iban_cifrato, profilo.intestatario
    nota.full_clean(exclude=["stato"])
    nota.save()
    registra("nota.creata", nota, utente=utente, descrizione="Bozza creata")
    return nota


@transaction.atomic
def modifica_testata(
    nota: NotaSpese, utente: Any, *, evento: Any, incarico: str, centro: Any
) -> NotaSpese:
    _blocca_evento(evento)
    nota = _bozza(nota, utente)
    nota.evento, nota.incarico, nota.centro = evento, incarico, centro
    nota.full_clean(exclude=["stato"])
    nota.save()
    return nota


# --- IBAN ---------------------------------------------------------------------------------


@transaction.atomic
def salva_profilo(
    utente: Any, valore: str, intestatario: str, *, di: dict[str, int]
) -> ProfiloPagamento:
    """`di` è {"capo_id": …} o {"esterno_id": …}. Lo storico non contiene l'IBAN, nemmeno in parte."""
    if di != {"capo_id": piattaforma().capo_id(utente)}:
        richiedi_segreteria(utente)
    valore = iban.normalizza(valore)
    profilo, _ = ProfiloPagamento.objects.get_or_create(defaults=None, **di)
    profilo = ProfiloPagamento.objects.select_for_update(of=("self",)).get(pk=profilo.pk)
    if (profilo._iban(), profilo.intestatario) != (valore, intestatario):
        profilo.imposta_iban(valore)
        profilo.intestatario = intestatario
        profilo.save()
        registra("iban.modificato", profilo, utente=utente, descrizione="IBAN modificato")
    return profilo


@transaction.atomic
def imposta_iban(
    nota: NotaSpese, utente: Any, valore: str, intestatario: str, *, anche_profilo: bool = False
) -> NotaSpese:
    """In bozza lo cambia il titolare; durante la verifica la segreteria, e il capo viene avvisato."""
    nota = blocca(nota)
    if nota.stato == Stato.BOZZA:
        richiedi_titolare(utente, nota)
    elif nota.stato == Stato.IN_VERIFICA:
        richiedi_segreteria(utente)
    else:
        raise ValidationError("In questo momento l'IBAN della nota non si può cambiare.")
    valore = iban.normalizza(valore)
    if (nota._iban(), nota.intestatario) != (valore, intestatario):
        nota.imposta_iban(valore)
        nota.intestatario = intestatario
        nota.save()
        registra("nota.iban", nota, utente=utente, descrizione="IBAN della nota modificato")
        if nota.stato == Stato.IN_VERIFICA:
            avvisa_titolare(
                nota,
                "IBAN modificato",
                "La segreteria ha cambiato l'IBAN su cui verrà pagata la nota.",
                "nota_iban",
            )
    if anche_profilo:
        di = {"capo_id": nota.capo_id} if nota.capo_id else {"esterno_id": nota.esterno_id}
        salva_profilo(utente, valore, intestatario, di=di)  # type: ignore[arg-type]
    return nota


def avvisa_titolare(nota: NotaSpese, titolo: str, testo: str, modello: str) -> None:
    """Un beneficiario esterno non ha un account: lo informa la segreteria."""
    if nota.capo_id is None:
        return
    p = piattaforma()
    p.avvisa(
        [p.utente_del_capo(nota.capo_id)],
        f"{nota}: {titolo.lower()}" if nota.numero else titolo,
        f"{testo}\n\nEvento: {nota.evento}",
        f"/note-spese/{nota.pk}/",
        modello,
    )


# --- Righe --------------------------------------------------------------------------------


def _controlla_riga(riga: RigaSpesa) -> None:
    categoria = riga.categoria
    if not categoria.attiva:
        raise ValidationError({"categoria": "Questa categoria non si usa più."})
    if riga.data > timezone.localdate():
        raise ValidationError({"data": "La data della spesa è nel futuro."})
    if categoria.richiede_descrizione and not riga.descrizione.strip():
        raise ValidationError({"descrizione": "Per questa categoria serve una descrizione."})


@transaction.atomic
def salva_spesa(
    nota: NotaSpese,
    utente: Any,
    *,
    categoria: CategoriaSpesa,
    data: datetime.date,
    importo: int,
    descrizione: str = "",
    tratta: str = "",
    riga: RigaSpesa | None = None,
) -> RigaSpesa:
    """Spesa con un documento: l'importo lo scrive il capo."""
    nota = _bozza(nota, utente)
    riga = nota.righe.get(pk=riga.pk) if riga else RigaSpesa(nota=nota)
    if categoria.in_auto or (riga.pk and riga.categoria.in_auto):
        raise ValidationError("Per l'auto l'importo si calcola: non si può scrivere.")
    if importo <= 0:
        raise ValidationError({"importo": "L'importo deve essere maggiore di zero."})
    riga.categoria, riga.data, riga.importo = categoria, data, importo
    riga.descrizione, riga.tratta = descrizione.strip(), tratta.strip()
    _controlla_riga(riga)
    if categoria.richiede_tratta and not riga.tratta:
        raise ValidationError({"tratta": "Per questa categoria serve la tratta."})
    riga.full_clean()
    riga.save()
    return riga


def _chiedi_distanza(partenza: Localita, arrivo: Localita) -> Decimal | None:
    """None se il servizio non risponde: la riga resta senza importo e viene segnalata."""
    try:
        return openrouteservice.distanza_km(partenza, arrivo)
    except openrouteservice.ServizioNonDisponibile:
        return None


def salva_viaggio(
    nota: NotaSpese,
    utente: Any,
    *,
    categoria: CategoriaSpesa,
    data: datetime.date,
    partenza: Localita,
    arrivo: Localita,
    targa: str,
    passeggeri: list[Persona] | None = None,
    altri: list[str] | None = None,
    riga: RigaSpesa | None = None,
) -> RigaSpesa:
    """Riga auto: distanza da OpenRouteService, importo calcolato. `altri` sono nomi liberi."""
    if partenza == arrivo:
        raise ValidationError({"arrivo": "Partenza e arrivo sono uguali."})
    richiedi_titolare(utente, nota)
    if nota.stato != Stato.BOZZA:
        raise ValidationError("La nota non è più in bozza: non si può modificare.")
    stessa = riga is not None and (riga.partenza_id, riga.arrivo_id) == (partenza.pk, arrivo.pk)
    da_chiedere = riga is None or not stessa or riga.distanza_km is None
    km = _chiedi_distanza(partenza, arrivo) if da_chiedere else None
    with transaction.atomic():
        nota = _bozza(nota, utente)
        riga = nota.righe.get(pk=riga.pk) if riga else RigaSpesa(nota=nota)
        if not categoria.in_auto or (riga.pk and not riga.categoria.in_auto):
            raise ValidationError("Questa categoria non è un viaggio in auto.")
        if categoria.calcolo == Calcolo.ANDATA_RITORNO:
            altre = nota.righe.filter(categoria__calcolo=Calcolo.ANDATA_RITORNO).exclude(pk=riga.pk)
            if altre.count() >= chilometri.MAX_ANDATA_RITORNO:
                raise ValidationError(
                    "L'andata e il ritorno ci sono già: per gli altri viaggi usa «altri spostamenti»."
                )
        riga.categoria, riga.data, riga.targa = categoria, data, _targa(targa)
        riga.partenza, riga.arrivo = partenza, arrivo
        _controlla_riga(riga)
        if da_chiedere:
            chilometri.congela_distanza(riga, km)
        riga.full_clean()
        riga.save()
        riga.passeggeri.all().delete()
        chiavi: set[str] = set()
        for persona in passeggeri or []:
            if persona.chiave == f"capo-{nota.capo_id}":
                raise ValidationError("Chi guida non va indicato fra i passeggeri.")
            if persona.chiave not in chiavi:
                chiavi.add(persona.chiave)
                Passeggero.objects.create(
                    riga=riga, nome=persona.nome, capo_id=_campi_persona(persona)["capo_id"]
                )
        for nome in altri or []:
            Passeggero.objects.create(riga=riga, nome=nome)
        chilometri.ricalcola(nota)
    riga.refresh_from_db()
    return riga


def _targa(testo: str) -> str:
    targa = "".join(c for c in testo.upper() if c.isalnum())
    if not targa:
        raise ValidationError({"targa": "Indica la targa dell'auto."})
    return targa


def aggiungi_ritorno(riga: RigaSpesa, utente: Any, data: datetime.date) -> RigaSpesa:
    """La stessa riga con partenza e arrivo invertiti (D-20)."""
    if riga.categoria.calcolo != Calcolo.ANDATA_RITORNO or not riga.partenza or not riga.arrivo:
        raise ValidationError("Il ritorno si aggiunge solo a un viaggio di andata e ritorno.")
    p = piattaforma()
    presenti = list(riga.passeggeri.all())
    persone = [p.persona(f"capo-{x.capo_id}") for x in presenti if x.capo_id]
    return salva_viaggio(
        riga.nota,
        utente,
        categoria=riga.categoria,
        data=data,
        partenza=riga.arrivo,
        arrivo=riga.partenza,
        targa=riga.targa,
        passeggeri=[x for x in persone if x],
        altri=[x.nome for x in presenti if not x.capo_id],
    )


def riprova_distanze(nota: NotaSpese, utente: Any) -> int:
    """Richiede le distanze mancanti e ricalcola. Restituisce quante righe restano senza importo."""
    in_verifica = nota.stato == Stato.IN_VERIFICA and piattaforma().e_segreteria(utente)
    if not in_verifica:
        richiedi_titolare(utente, nota)
    trovate = {
        r.pk: _chiedi_distanza(r.partenza, r.arrivo)
        for r in nota.righe.select_related("partenza", "arrivo")
        if r.partenza and r.arrivo and r.km is None
    }
    with transaction.atomic():
        nota = blocca(nota)
        if nota.stato != (Stato.IN_VERIFICA if in_verifica else Stato.BOZZA):
            raise ValidationError("La nota nel frattempo è cambiata: ricarica la pagina.")
        for riga in nota.righe.filter(pk__in=trovate, distanza_km=None):
            if trovate[riga.pk] is not None:
                chilometri.congela_distanza(riga, trovate[riga.pk])
                riga.save()
        chilometri.ricalcola(nota)
    return nota.righe_da_calcolare


def _elimina_allegati(allegati: Any) -> None:
    for allegato in allegati:
        archivio, nome = allegato.file.storage, allegato.file.name
        allegato.delete()
        transaction.on_commit(partial(archivio.delete, nome))


@transaction.atomic
def elimina_riga(riga: RigaSpesa, utente: Any) -> None:
    """Con la riga se ne vanno i giustificativi che coprivano solo quella."""
    nota = _bozza(riga.nota, utente)
    collegati = list(riga.allegati.all())
    riga.delete()
    _elimina_allegati(a for a in collegati if not a.righe.exists())
    chilometri.ricalcola(nota)


# --- Giustificativi -----------------------------------------------------------------------


def puo_allegare(riga: RigaSpesa, nota: NotaSpese) -> bool:
    """In bozza a tutte le righe; con la nota da integrare solo alla riga del rilievo."""
    return nota.stato == Stato.BOZZA or (
        nota.stato == Stato.DA_INTEGRARE and nota.rilievo_riga_id == riga.pk
    )


@transaction.atomic
def carica(nota: NotaSpese, utente: Any, file: Any, righe: list[RigaSpesa]) -> Allegato:
    richiedi_titolare(utente, nota)
    nota = blocca(nota)
    if not righe or any(r.nota_id != nota.pk for r in righe):
        raise ValidationError("Scegli almeno una spesa di questa nota.")
    for riga in righe:
        if not puo_allegare(riga, nota):
            raise ValidationError("In questo momento non si possono aggiungere giustificativi.")
        if riga.allegati.count() >= giustificativi.MAX_PER_RIGA:
            raise ValidationError(f"«{riga}» ha già {giustificativi.MAX_PER_RIGA} giustificativi.")
    contenuto, nome, tipo = giustificativi.prepara(file)
    allegato = Allegato.objects.create(
        nota=nota, file=contenuto, nome=nome, tipo=tipo, caricato_da=utente
    )
    allegato.righe.set(righe)
    if nota.stato == Stato.DA_INTEGRARE:
        registra(
            "nota.giustificativo", nota, utente=utente, descrizione="Nuovo giustificativo caricato"
        )
    return allegato


@transaction.atomic
def elimina_allegato(allegato: Allegato, utente: Any) -> None:
    _bozza(allegato.nota, utente)
    _elimina_allegati([allegato])


@transaction.atomic
def cancella_iban_profilo(capo_id: int) -> None:
    """Per la conservazione dei dati (A-08): toglie l'IBAN proposto, non quello delle note."""
    ProfiloPagamento.objects.filter(capo=capo_id).delete()
