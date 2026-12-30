"""L'unico punto che cambia lo stato di una nota (D-18): permessi, blocco della riga, storico, avvisi."""

import datetime
from collections.abc import Callable
from decimal import Decimal
from typing import Any

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone
from django_fsm import can_proceed

from timone.core.anno import anno_scout, etichetta
from timone.core.storico import registra

from . import chilometri
from .compilazione import avvisa_titolare, blocca, richiedi_segreteria, richiedi_titolare
from .interfacce import Collegio, piattaforma
from .models import AnnoNote, Autorizzazione, Impostazioni, NotaSpese, RigaSpesa, Stato
from .visibilita import e_beneficiario

# Funzioni eseguite nella stessa transazione della liquidazione, con la nota già aggiornata.
# F7 vi aggiunge la coda delle copie su Drive: solo scritture nel database, mai chiamate di rete.
DOPO_LIQUIDAZIONE: list[Callable[[NotaSpese], object]] = []


def _passa(nota: NotaSpese, passaggio: Callable[[], None]) -> None:
    if not can_proceed(passaggio):
        raise ValidationError(f"Non si può fare: la nota ora è «{nota.get_stato_display()}».")  # type: ignore[attr-defined]
    passaggio()
    nota.save()


def _motivo(testo: str) -> str:
    if not testo.strip():
        raise ValidationError("Scrivi il motivo.")
    return testo.strip()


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
    _passa(nota, nota._invia)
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
    _passa(nota, nota._annulla)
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
    _passa(nota, nota._integra)
    registra("nota.integrata", nota, utente=utente, descrizione="Integrata e rimandata in verifica")
    return nota


@transaction.atomic
def conferma(nota: NotaSpese, utente: Any) -> NotaSpese:
    """Basta l'assenso alla correzione."""
    richiedi_titolare(utente, nota)
    nota = blocca(nota)
    _passa(nota, nota._conferma)
    registra("nota.confermata", nota, utente=utente, descrizione="Correzione confermata")
    return nota


# --- La segreteria ------------------------------------------------------------------------


@transaction.atomic
def prendi_in_carico(nota: NotaSpese, utente: Any) -> NotaSpese:
    richiedi_segreteria(utente)
    nota = blocca(nota)
    _passa(nota, nota._prendi_in_carico)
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
    motivo = _motivo(motivo)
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
    motivo = _motivo(motivo)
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
    nota.rilievo_riga, nota.rilievo, nota.rilievo_il = riga, _motivo(testo), timezone.now()


@transaction.atomic
def chiedi_integrazione(nota: NotaSpese, utente: Any, riga: RigaSpesa, testo: str) -> NotaSpese:
    nota = _in_verifica(nota, utente)
    _rilievo(nota, riga, testo)
    _passa(nota, nota._chiedi_integrazione)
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
    _passa(nota, nota._chiedi_conferma)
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
    nota.motivo_respinta = _motivo(motivo)
    _passa(nota, nota._respingi)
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
    _passa(nota, nota._approva)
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
def liquida(nota: NotaSpese, utente: Any, *, data: datetime.date, riferimento: str) -> NotaSpese:
    """Registra un bonifico già fatto. Il budget si consuma nell'anno del pagamento. Non si annulla."""
    richiedi_segreteria(utente)
    nota = blocca(nota)
    if data > timezone.localdate():
        raise ValidationError({"data": "La data del pagamento è nel futuro."})
    if nota.inviata_il and data < timezone.localdate(nota.inviata_il):
        raise ValidationError({"data": "Il pagamento viene prima dell'invio della nota."})
    if not riferimento.strip():
        raise ValidationError({"riferimento": "Scrivi il riferimento del bonifico."})
    nota.pagata_il, nota.riferimento_pagamento = data, riferimento.strip()
    nota.anno_pagamento = anno_scout(data)
    _passa(nota, nota._liquida)
    registra(
        "nota.liquidata",
        nota,
        utente=utente,
        descrizione=f"Pagata il {data:%d/%m/%Y}, riferimento {nota.riferimento_pagamento}",
        totale=nota.totale,
    )
    for funzione in DOPO_LIQUIDAZIONE:
        funzione(nota)
    avvisa_titolare(nota, "Nota pagata", f"Bonifico del {data:%d/%m/%Y}.", "nota_liquidata")
    return nota


# --- Chi autorizza (D-19) -----------------------------------------------------------------


def _firme_sufficienti(nota: NotaSpese, collegio: Collegio) -> bool:
    """Singola: ne basta una. Doppia: tutti quelli in carica oggi, quindi uno solo se è solo."""
    firme = list(nota.autorizzazioni.filter(giro=nota.giro))
    if any(f.organo == "ADMIN" for f in firme):
        return True
    if Impostazioni.correnti().regola == Impostazioni.Regola.SINGOLA:
        return bool(firme)
    in_carica = {t.capo_id for t in collegio.titolari}
    return bool(in_carica) and in_carica <= {f.titolare_id for f in firme}


def _decide_di_persona(utente: Any) -> bool:
    """Chi impersona non firma al posto di un altro, o darebbe da solo le due firme. Fa eccezione
    l'amministratore, che può sempre autorizzare (§ 8)."""
    reale = getattr(utente, "utente_reale", None)
    return reale is None or piattaforma().e_amministratore(reale)


def puo_decidere(utente: Any, nota: NotaSpese) -> bool:
    """Può autorizzare o rimandare adesso. L'amministratore può sempre (§ 8)."""
    p = piattaforma()
    return (
        nota.stato == Stato.APPROVATA
        and _decide_di_persona(utente)
        and (p.titolare_per(utente, p.collegio()) is not None or p.e_amministratore(utente))
    )


@transaction.atomic
def autorizza(nota: NotaSpese, utente: Any) -> NotaSpese:
    """Registra la firma; la nota passa di stato quando le firme bastano.

    Chi ha già firmato può ripetere il comando: serve se nel frattempo è cambiata la regola o un
    posto è rimasto vacante.
    """
    p = piattaforma()
    collegio = p.collegio()
    titolare = p.titolare_per(utente, collegio)
    if titolare is None and not p.e_amministratore(utente):
        raise PermissionDenied
    if not _decide_di_persona(utente):
        raise PermissionDenied
    nota = blocca(nota)
    if nota.stato == Stato.APPROVATA:
        firme = nota.autorizzazioni.filter(giro=nota.giro)
        gia_firmata = firme.filter(utente=utente).exists() or (
            titolare is not None and firme.filter(titolare=titolare.capo_id).exists()
        )
        if not gia_firmata:
            firma = Autorizzazione.objects.create(
                nota=nota,
                giro=nota.giro,
                organo=collegio.organo if titolare else "ADMIN",
                titolare_id=titolare.capo_id if titolare else None,
                utente=utente,
                nome=_nome_firma(utente, titolare.capo_id if titolare else None, collegio),
            )
            registra(
                "nota.firma",
                nota,
                utente=utente,
                descrizione=f"Autorizzata da {firma.nome}",
                propria=e_beneficiario(utente, nota),
            )
        if not _firme_sufficienti(nota, collegio):
            if gia_firmata:
                raise ValidationError(
                    "La tua autorizzazione c'è già: manca quella dell'altro posto."
                )
            return nota
    _passa(nota, nota._autorizza)
    return nota


def _nome_firma(utente: Any, titolare: int | None, collegio: Collegio) -> str:
    p = piattaforma()
    capo = p.capo_id(utente)
    persona = p.persona(f"capo-{capo}") if capo else None
    nome = persona.nome if persona else "Amministratore"
    if titolare is None:
        return f"{nome} (amministratore)" if persona else nome
    if titolare != capo:
        delegante = next(t.nome for t in collegio.titolari if t.capo_id == titolare)
        return f"{nome}, delega di {delegante}"
    return nome


@transaction.atomic
def rimanda(nota: NotaSpese, utente: Any, motivo: str) -> NotaSpese:
    """Torna alla segreteria; le firme già date non valgono per il giro successivo."""
    p = piattaforma()
    if p.titolare_per(utente, p.collegio()) is None and not p.e_amministratore(utente):
        raise PermissionDenied
    if not _decide_di_persona(utente):
        raise PermissionDenied
    nota = blocca(nota)
    nota.motivo_rinvio = _motivo(motivo)
    nota.giro += 1
    _passa(nota, nota._rimanda)
    registra(
        "nota.rimandata",
        nota,
        utente=utente,
        descrizione=f"Rimandata in verifica: {nota.motivo_rinvio}",
    )
    if nota.approvata_da:
        p.avvisa(
            [nota.approvata_da],
            f"{nota} rimandata in verifica",
            f"Motivo: {nota.motivo_rinvio}",
            f"/note-spese/{nota.pk}/",
            "nota_rimandata",
        )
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
        _passa(nota, nota._decadi)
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


# --- Unione di due eventi -------------------------------------------------------------------


@transaction.atomic
def sposta_evento(evento: Any, destinazione: Any, utente: Any) -> int:
    """Chiamata dal modulo degli eventi quando ne unisce due: le note passano al secondo."""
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
