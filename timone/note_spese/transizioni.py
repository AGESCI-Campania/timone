"""L'unico punto che cambia lo stato di una nota (D-18): permessi, blocco della riga, storico, avvisi."""

import datetime
from collections.abc import Callable
from decimal import Decimal
from typing import Any

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from timone.core.anno import anno_scout, etichetta
from timone.core.denaro import in_euro
from timone.core.storico import registra

from . import anticipi, chilometri, passaggi
from .compilazione import richiedi_titolare
from .interfacce import piattaforma
from .models import AnnoNote, Impostazioni, NotaSpese, RigaSpesa, Stato
from .passaggi import (
    avvisa_titolare,
    blocca,
    controlla_data,
    motivo_scritto,
    passa,
    richiedi_segreteria,
    riferimento_scritto,
)
from .visibilita import e_beneficiario

# Funzioni eseguite nella stessa transazione della liquidazione, con la nota già aggiornata.
# `copie.py` vi aggiunge la coda delle copie su Drive: solo scritture nel database, mai chiamate di rete.
DOPO_LIQUIDAZIONE: list[Callable[[NotaSpese], object]] = []


# --- Il titolare --------------------------------------------------------------------------


def _anno_delle_spese(nota: NotaSpese) -> int | None:
    prima = nota.righe.order_by("data").values_list("data", flat=True).first()
    return anno_scout(prima) if prima else None


def _controlla_invio(nota: NotaSpese) -> None:
    righe = list(nota.righe.select_related("categoria").prefetch_related("allegati"))
    if not righe:
        raise ValidationError("Aggiungi almeno una spesa.")
    senza = [str(r) for r in righe if r.manca_giustificativo]
    if senza:
        raise ValidationError(f"Manca il giustificativo di: {'; '.join(senza)}.")
    if not nota.iban_cifrato or not nota.intestatario:
        raise ValidationError("Indica l'IBAN su cui ricevere il rimborso.")


@transaction.atomic
def invia(nota: NotaSpese, utente: Any, *, dichiarazione: bool) -> NotaSpese:
    """Assegna il numero. L'anno si blocca prima della nota, come fa la chiusura dell'anno."""
    richiedi_titolare(utente, nota)
    if not dichiarazione:
        raise ValidationError("Per inviare serve la dichiarazione.")
    anno = _anno_delle_spese(nota)
    if anno is None:
        raise ValidationError("Aggiungi almeno una spesa.")
    AnnoNote.objects.get_or_create(anno=anno)
    riga_anno = AnnoNote.objects.select_for_update(of=("self",)).get(anno=anno)
    if AnnoNote.objects.filter(anno__gte=anno, chiuso_il__isnull=False).exists():
        raise ValidationError(f"L'anno {etichetta(anno)} è chiuso: contatta la segreteria.")
    nota = blocca(nota)
    if nota.stato == Stato.BOZZA:
        if _anno_delle_spese(nota) != anno:
            raise ValidationError("La nota nel frattempo è cambiata: controlla e riprova.")
        _controlla_invio(nota)
        riga_anno.ultimo_numero += 1
        nota.numero = f"{anno}/{riga_anno.ultimo_numero:04d}"
        nota.anno_spesa = anno
        nota.inviata_il, nota.inviata_da = timezone.now(), utente
    passa(nota, nota._invia)
    riga_anno.save(update_fields=["ultimo_numero"])
    registra(
        "nota.inviata",
        nota,
        utente=utente,
        descrizione=f"Inviata con la dichiarazione «{piattaforma().ente.dichiarazione}»",
        numero=nota.numero,
        totale=nota.totale,
    )
    return nota


@transaction.atomic
def annulla(nota: NotaSpese, utente: Any) -> NotaSpese:
    richiedi_titolare(utente, nota)
    nota = blocca(nota)
    passa(nota, nota._annulla)
    registra("nota.annullata", nota, utente=utente, descrizione="Annullata")
    return nota


def integrazione_pronta(nota: NotaSpese) -> bool:
    return bool(
        nota.rilievo_riga
        and nota.rilievo_il
        and nota.rilievo_riga.allegati.filter(caricato_il__gt=nota.rilievo_il).exists()
    )


@transaction.atomic
def integra(nota: NotaSpese, utente: Any) -> NotaSpese:
    """Serve un nuovo giustificativo sulla riga del rilievo."""
    richiedi_titolare(utente, nota)
    nota = blocca(nota)
    if nota.stato == Stato.DA_INTEGRARE and not integrazione_pronta(nota):
        raise ValidationError("Prima carica il nuovo giustificativo sulla spesa indicata.")
    passa(nota, nota._integra)
    registra("nota.integrata", nota, utente=utente, descrizione="Integrata e rimandata in verifica")
    return nota


@transaction.atomic
def conferma(nota: NotaSpese, utente: Any) -> NotaSpese:
    """Basta l'assenso alla correzione."""
    richiedi_titolare(utente, nota)
    nota = blocca(nota)
    passa(nota, nota._conferma)
    registra("nota.confermata", nota, utente=utente, descrizione="Correzione confermata")
    return nota


# --- La segreteria ------------------------------------------------------------------------


@transaction.atomic
def prendi_in_carico(nota: NotaSpese, utente: Any) -> NotaSpese:
    richiedi_segreteria(utente)
    nota = blocca(nota)
    passa(nota, nota._prendi_in_carico)
    registra("nota.in_verifica", nota, utente=utente, descrizione="Presa in carico")
    return nota


def _in_verifica(nota: NotaSpese, utente: Any) -> NotaSpese:
    richiedi_segreteria(utente)
    nota = blocca(nota)
    if nota.stato != Stato.IN_VERIFICA:
        raise ValidationError("Si può fare solo mentre la nota è in verifica.")
    return nota


@transaction.atomic
def correggi_importo(riga: RigaSpesa, utente: Any, importo: int, motivo: str) -> RigaSpesa:
    """Conserva l'importo chiesto dal capo. Zero = spesa non riconosciuta."""
    nota = _in_verifica(riga.nota, utente)
    motivo = motivo_scritto(motivo)
    riga = nota.righe.get(pk=riga.pk)
    if importo < 0:
        raise ValidationError("L'importo non può essere negativo.")
    prima = riga.importo
    if prima == importo:
        return riga
    if not riga.corretta and prima is not None:
        riga.importo_originale, riga.corretta = prima, True
    riga.importo = importo
    riga.importo_a_mano = riga.categoria.in_auto
    riga.save()
    registra(
        "nota.importo_corretto",
        nota,
        utente=utente,
        descrizione=f"{riga}: importo corretto. {motivo}",
        riga=riga.pk,
        importo=[prima, importo],
    )
    return riga


@transaction.atomic
def correggi_km(riga: RigaSpesa, utente: Any, km: Decimal, motivo: str) -> RigaSpesa:
    """Corregge la distanza e ricalcola: con andata e ritorno può cambiare anche l'altra riga."""
    nota = _in_verifica(riga.nota, utente)
    motivo = motivo_scritto(motivo)
    riga = nota.righe.get(pk=riga.pk)
    if not riga.categoria.in_auto or km <= 0:
        raise ValidationError("Distanza non valida.")
    prima = riga.km
    riga.distanza_corretta_km, riga.importo_a_mano = km, False
    riga.save()
    chilometri.ricalcola(nota)
    registra(
        "nota.km_corretti",
        nota,
        utente=utente,
        descrizione=f"{riga}: distanza corretta. {motivo}",
        riga=riga.pk,
        km=[str(prima) if prima is not None else None, str(km)],
    )
    riga.refresh_from_db()
    return riga


@transaction.atomic
def imposta_centro(nota: NotaSpese, utente: Any, centro: Any) -> NotaSpese:
    nota = _in_verifica(nota, utente)
    prima = nota.centro
    if prima != centro:
        nota.centro = centro
        nota.save()
        registra(
            "nota.centro",
            nota,
            utente=utente,
            descrizione=f"Centro di costo: da «{prima or 'nessuno'}» a «{centro}»",
            centro=[prima.pk if prima else None, centro.pk],
        )
    return nota


@transaction.atomic
def segna_originali(nota: NotaSpese, utente: Any, ricevuti: bool) -> NotaSpese:
    richiedi_segreteria(utente)
    nota = blocca(nota)
    if nota.numero is None:
        raise ValidationError("La nota non è ancora stata inviata.")
    nota.originali_ricevuti_il = timezone.localdate() if ricevuti else None
    nota.save()
    registra(
        "nota.originali",
        nota,
        utente=utente,
        descrizione="Originali di carta ricevuti"
        if ricevuti
        else "Originali di carta: non arrivati",
    )
    return nota


def _rilievo(nota: NotaSpese, riga: RigaSpesa, testo: str) -> None:
    if riga.nota_id != nota.pk:
        raise ValidationError("La spesa non è di questa nota.")
    nota.rilievo_riga, nota.rilievo, nota.rilievo_il = riga, motivo_scritto(testo), timezone.now()


@transaction.atomic
def chiedi_integrazione(nota: NotaSpese, utente: Any, riga: RigaSpesa, testo: str) -> NotaSpese:
    nota = _in_verifica(nota, utente)
    _rilievo(nota, riga, testo)
    passa(nota, nota._chiedi_integrazione)
    registra(
        "nota.da_integrare",
        nota,
        utente=utente,
        descrizione=f"Da integrare, {riga}: {nota.rilievo}",
    )
    avvisa_titolare(
        nota,
        "Serve un nuovo giustificativo",
        f"Spesa: {riga}\nMotivo: {nota.rilievo}",
        "nota_da_integrare",
    )
    return nota


@transaction.atomic
def chiedi_conferma(nota: NotaSpese, utente: Any, riga: RigaSpesa, testo: str) -> NotaSpese:
    nota = _in_verifica(nota, utente)
    _rilievo(nota, riga, testo)
    passa(nota, nota._chiedi_conferma)
    registra(
        "nota.da_confermare",
        nota,
        utente=utente,
        descrizione=f"Da confermare, {riga}: {nota.rilievo}",
    )
    avvisa_titolare(
        nota,
        "Conferma una correzione",
        f"Spesa: {riga}\nCorrezione: {nota.rilievo}",
        "nota_da_confermare",
    )
    return nota


@transaction.atomic
def respingi(nota: NotaSpese, utente: Any, motivo: str) -> NotaSpese:
    nota = _in_verifica(nota, utente)
    nota.motivo_respinta = motivo_scritto(motivo)
    passa(nota, nota._respingi)
    registra("nota.respinta", nota, utente=utente, descrizione=f"Respinta: {nota.motivo_respinta}")
    avvisa_titolare(nota, "Nota respinta", f"Motivo: {nota.motivo_respinta}", "nota_respinta")
    return nota


@transaction.atomic
def approva(nota: NotaSpese, utente: Any) -> NotaSpese:
    nota = _in_verifica(nota, utente)
    if nota.centro_id is None:
        raise ValidationError("Prima scegli il centro di costo.")
    if nota.righe_da_calcolare:
        raise ValidationError("Una o più spese sono senza importo: correggile prima di approvare.")
    if nota.totale <= 0:
        raise ValidationError("Il totale è zero: la nota va respinta, non approvata.")
    nota.approvata_da = utente
    passa(nota, nota._approva)
    anticipi.aggancia(nota)
    registra(
        "nota.approvata",
        nota,
        utente=utente,
        descrizione="Approvata dalla segreteria",
        totale=nota.totale,
        propria=e_beneficiario(utente, nota),
    )
    avvisa_titolare(
        nota, "Nota approvata", "Ora deve essere autorizzata, poi verrà pagata.", "nota_approvata"
    )
    return nota


@transaction.atomic
def liquida(
    nota: NotaSpese,
    utente: Any,
    *,
    data: datetime.date,
    riferimento: str = "",
    importo_visto: int | None = None,
) -> NotaSpese:
    """Registra un bonifico già fatto. Il budget si consuma nell'anno del pagamento. Non si annulla.

    Se l'anticipo copre tutte le spese non c'è nessun bonifico e `riferimento` non serve.
    `importo_visto` è l'importo da pagare mostrato a chi conferma: se intanto è cambiato ci si ferma.
    """
    richiedi_segreteria(utente)
    nota = blocca(nota)
    if nota.stato == Stato.AUTORIZZATA:
        # Un evento o un socio unito dopo l'approvazione può aver portato un altro anticipo
        anticipi.aggancia(nota)
    conto = anticipi.conto(nota)
    if importo_visto is not None and importo_visto != conto.da_pagare:
        raise ValidationError(
            f"Intanto l'importo da pagare è diventato {in_euro(conto.da_pagare)}: controlla e riprova."
        )
    controlla_data(
        data,
        timezone.localdate(nota.inviata_il) if nota.inviata_il else None,
        "dell'invio della nota",
    )
    nota.pagata_il = data
    nota.riferimento_pagamento = riferimento_scritto(riferimento) if conto.da_pagare else ""
    nota.anno_pagamento = anno_scout(data)
    passa(nota, nota._liquida)
    registra(
        "nota.liquidata",
        nota,
        utente=utente,
        descrizione=f"Pagata il {data:%d/%m/%Y}, riferimento {nota.riferimento_pagamento}"
        if conto.da_pagare
        else f"Chiusa il {data:%d/%m/%Y} senza bonifico: le spese erano già coperte dall'anticipo",
        totale=conto.spese,
        anticipo=conto.anticipo,
        pagato=conto.da_pagare,
    )
    anticipi.chiudi_coperti(nota, utente)
    for funzione in DOPO_LIQUIDAZIONE:
        funzione(nota)
    if conto.da_pagare:
        testo = f"Bonifico di {in_euro(conto.da_pagare)} del {data:%d/%m/%Y}."
    else:
        testo = "Le spese erano già coperte dall'anticipo: non c'è nessun bonifico."
    if conto.da_restituire:
        testo += (
            f"\n\nL'anticipo era più alto delle spese: devi restituire {in_euro(conto.da_restituire)}. "
            "Contatta la segreteria per sapere come fare."
        )
    avvisa_titolare(
        nota, "Nota pagata" if conto.da_pagare else "Nota chiusa", testo, "nota_liquidata"
    )
    return nota


# --- Chi autorizza (D-19): stesse regole degli anticipi, in `passaggi.py` ---------------------


def autorizza(nota: NotaSpese, utente: Any) -> NotaSpese:
    return passaggi.autorizza(nota, utente)


@transaction.atomic
def rimanda(nota: NotaSpese, utente: Any, motivo: str) -> NotaSpese:
    """Torna alla segreteria. Gli anticipi tornano liberi: si scalano di nuovo all'approvazione."""
    nota = passaggi.rimanda(nota, utente, motivo)
    anticipi.stacca(nota)
    return nota


# --- Chiusura dell'anno (D-18) ------------------------------------------------------------


def bozze_che_decadono(anno: int) -> list[NotaSpese]:
    """Bozze con la prima spesa nell'anno indicato o prima; senza spese vale il giorno di creazione."""
    return [
        nota
        for nota in NotaSpese.objects.filter(stato=Stato.BOZZA).select_related("evento", "capo")
        if (_anno_delle_spese(nota) or anno_scout(timezone.localdate(nota.creata_il))) <= anno
    ]


def anni_da_chiudere() -> list[int]:
    """Solo anni finiti, dopo l'ultimo chiuso, che hanno note o bozze."""
    corrente = anno_scout()
    ultimo = (
        AnnoNote.objects.filter(chiuso_il__isnull=False).values_list("anno", flat=True).first() or 0
    )
    con_note = set(AnnoNote.objects.filter(ultimo_numero__gt=0).values_list("anno", flat=True))
    con_bozze = {
        _anno_delle_spese(n) or anno_scout(timezone.localdate(n.creata_il))
        for n in NotaSpese.objects.filter(stato=Stato.BOZZA)
    }
    return sorted(a for a in con_note | con_bozze if ultimo < a < corrente)


@transaction.atomic
def chiudi_anno(anno: int, utente: Any, *, bozze_viste: int) -> int:
    """Le bozze decadono e per quell'anno non si inviano più note. `bozze_viste` è il numero mostrato."""
    richiedi_segreteria(utente)
    if anno >= anno_scout():
        raise ValidationError("Si può chiudere solo un anno scout già finito.")
    AnnoNote.objects.get_or_create(anno=anno)
    riga_anno = AnnoNote.objects.select_for_update(of=("self",)).get(anno=anno)
    if AnnoNote.objects.filter(anno__gte=anno, chiuso_il__isnull=False).exists():
        raise ValidationError(f"L'anno {etichetta(anno)} è già chiuso.")
    bozze = []
    for nota in bozze_che_decadono(anno):
        nota = blocca(nota)
        if nota.stato == Stato.BOZZA:
            bozze.append(nota)
    if len(bozze) != bozze_viste:
        raise ValidationError(
            f"Nel frattempo le bozze sono diventate {len(bozze)}: controlla e conferma di nuovo."
        )
    for nota in bozze:
        passa(nota, nota._decadi)
        registra(
            "nota.decaduta",
            nota,
            utente=utente,
            descrizione=f"Decaduta con la chiusura dell'anno {etichetta(anno)}",
        )
        avvisa_titolare(
            nota,
            "Bozza decaduta",
            f"La segreteria ha chiuso l'anno {etichetta(anno)}: la bozza non si può più inviare.",
            "nota_decaduta",
        )
    riga_anno.chiuso_il, riga_anno.chiuso_da = timezone.now(), utente
    riga_anno.bozze_decadute = len(bozze)
    riga_anno.save()
    registra(
        "note.anno_chiuso",
        riga_anno,
        utente=utente,
        descrizione=f"Chiuso l'anno {etichetta(anno)}",
        bozze=len(bozze),
    )
    return len(bozze)


# --- Impostazioni -------------------------------------------------------------------------


def puo_cambiare_regola(utente: Any) -> bool:
    p = piattaforma()
    return p.e_organizzazione(utente) or p.e_amministratore(utente)


@transaction.atomic
def cambia_impostazioni(utente: Any, *, regola: str, originali: bool) -> Impostazioni:
    if not puo_cambiare_regola(utente):
        raise PermissionDenied
    Impostazioni.correnti()
    impostazioni = Impostazioni.objects.select_for_update().get(pk=1)
    prima = [impostazioni.regola, impostazioni.originali]
    impostazioni.regola, impostazioni.originali = regola, originali
    impostazioni.full_clean()
    impostazioni.save()
    if prima != [regola, originali]:
        registra(
            "note.impostazioni",
            impostazioni,
            utente=utente,
            descrizione="Impostazioni delle note spese modificate",
            prima=prima,
            dopo=[regola, originali],
        )
    return impostazioni


# --- Eventi creati dai capi (D-17) --------------------------------------------------------


@transaction.atomic
def convalida_evento(evento: Any, utente: Any) -> None:
    richiedi_segreteria(utente)
    piattaforma().convalida_evento(evento, utente)


@transaction.atomic
def unisci_eventi(evento: Any, destinazione: Any, utente: Any) -> int:
    """Sposta le note sull'evento giusto. L'evento unito resta nel database, fuori dagli elenchi."""
    richiedi_segreteria(utente)
    piattaforma().segna_unito(evento, destinazione, utente)
    note = list(NotaSpese.objects.select_for_update(of=("self",)).filter(evento=evento))
    for nota in note:
        nota.evento = destinazione
        nota.save()
        registra(
            "nota.evento",
            nota,
            utente=utente,
            descrizione=f"Evento «{evento}» unito a «{destinazione}»",
            evento=[evento.pk, destinazione.pk],
        )
    return len(note)
