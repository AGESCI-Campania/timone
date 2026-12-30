"""Modifiche al contenuto dei bilanci: prima nota, entrate, dati dell'evento, tabelle (D-43, D-44)."""

from typing import Any

from django.db import transaction
from django.db.models import Q
from django.db.models.signals import post_save

from timone.accounts import permessi
from timone.anagrafica.models import Capo
from timone.core.anno import anno_scout, inizio
from timone.core.storico import registra
from timone.eventi.models import Evento, TipoEvento
from timone.eventi.services import RegolaViolata, aggiorna_campi
from timone.eventi.services import blocca as blocca_evento

from .calcolo import quadro, variante_di
from .models import Bilancio, DatiSegreteria, EntrataBilancio, FondoGestione, RigaPrimaNota
from .transizioni import blocca, per_modifica
from .voci import A_QUOTA, Conto, Fase, Voce, entrate

ANNI_CONSERVAZIONE = 10  # dalla fine dell'anno scout dell'evento
RIGHE_MASSIME = 500  # il modello nazionale ne ha 147; oltre, il PDF diventa lento


def crea_bilanci(sender: Any, instance: Evento, created: bool, raw: bool = False, **_: Any) -> None:
    """Le due fasi nascono con l'evento, chiunque lo crei."""
    if created and not raw:
        Bilancio.objects.bulk_create(Bilancio(evento=instance, fase=f) for f in Fase)


def collega() -> None:
    post_save.connect(crea_bilanci, sender=Evento, dispatch_uid="bilanci.crea_bilanci")


# --- Prima nota ------------------------------------------------------------------------------


@transaction.atomic
def salva_riga(
    evento: Evento, fase: str, dati: dict[str, Any], *, utente: Any, pk: int | None = None
) -> RigaPrimaNota:
    bilancio = per_modifica(evento, fase, utente)
    if pk is None:
        if bilancio.righe.count() >= RIGHE_MASSIME:  # type: ignore[attr-defined]
            raise RegolaViolata(f"Un bilancio può avere al massimo {RIGHE_MASSIME} righe.")
        riga = RigaPrimaNota(bilancio=bilancio)
    else:
        riga = _riga(bilancio, pk)
    for campo in ("descrizione", "costo_unitario_cent", "quantita", "causale"):
        setattr(riga, campo, dati[campo])
    # A preventivo il modello nazionale non distingue cassa e banca
    riga.conto = dati["conto"] if fase == Fase.CONSUNTIVO else Conto.CASSA
    riga.save()
    registra(
        "bilancio.riga_salvata",
        bilancio,
        utente=utente,
        riga=riga.pk,
        nuova=pk is None,
        importo_cent=riga.importo_cent,
        causale=riga.causale,
    )
    return riga


def _riga(bilancio: Bilancio, pk: int) -> RigaPrimaNota:
    riga = bilancio.righe.filter(pk=pk).first()  # type: ignore[attr-defined]
    if riga is None:
        raise RegolaViolata("Questa riga non c'è più.")
    return riga


@transaction.atomic
def togli_riga(evento: Evento, fase: str, pk: int, *, utente: Any) -> None:
    bilancio = per_modifica(evento, fase, utente)
    riga = _riga(bilancio, pk)
    registra(
        "bilancio.riga_tolta",
        bilancio,
        utente=utente,
        riga=riga.pk,
        importo_cent=riga.importo_cent,
        causale=riga.causale,
    )
    riga.delete()


# --- Entrate e note --------------------------------------------------------------------------


@transaction.atomic
def salva_entrate(
    evento: Evento,
    fase: str,
    voci: dict[str, dict[str, Any]],
    *,
    note: str = "",
    note_fatture: str = "",
    utente: Any,
) -> None:
    """`voci`: per ogni voce i campi di EntrataBilancio. Le voci non previste si rifiutano."""
    bilancio = per_modifica(evento, fase, utente)
    ammesse = {d.voce.value for d in entrate(variante_di(bilancio), fase)}
    if set(voci) - ammesse:
        raise RegolaViolata("Il tipo di evento è cambiato: ricarica la pagina.")
    prima = quadro(bilancio).totale_entrate
    for voce, campi in voci.items():
        dati = dict(campi)
        if fase == Fase.PREVENTIVO:
            dati.update(conto=Conto.CASSA, banca_cent=0)
        if voce in A_QUOTA:
            dati.update(cassa_cent=0, banca_cent=0)
        elif voce == Voce.FONDO:
            dati["banca_cent"] = 0  # nel modello il fondo ha solo la colonna della cassa
        EntrataBilancio.objects.update_or_create(bilancio=bilancio, voce=voce, defaults=dati)
    bilancio.note, bilancio.note_fatture = note.strip(), note_fatture.strip()
    bilancio.save(update_fields=["note", "note_fatture"])
    registra(
        "bilancio.entrate",
        bilancio,
        utente=utente,
        prima_cent=prima,
        dopo_cent=quadro(bilancio).totale_entrate,
    )


# --- Dati dell'evento completati da chi compila ------------------------------------------------


@transaction.atomic
def completa_evento(evento: Evento, fase: str, dati: dict[str, Any], *, utente: Any) -> None:
    """Tipo, date e luogo (D-41). Il resto dell'evento lo corregge solo la segreteria."""
    evento = blocca_evento(evento)
    per_modifica(evento, fase, utente)
    aggiorna_campi(evento, {c: dati[c] for c in ("tipo", "dal", "al", "localita")}, utente=utente)


def controlla_cambio_tipo(evento: Evento, dati: dict[str, Any]) -> None:
    """Con il preventivo già inviato la versione del bilancio non può cambiare."""
    if "tipo" not in dati:
        return
    preventivo, _ = blocca(evento)
    tipo: TipoEvento | None = dati["tipo"]
    if preventivo.inviato_il and (tipo is None or tipo.variante != preventivo.variante):
        raise RegolaViolata(
            "Il preventivo è già stato inviato con l'altra versione del bilancio: "
            "per cambiare tipo la segreteria deve prima riaprirlo."
        )


# --- Tabelle della segreteria ------------------------------------------------------------------


@transaction.atomic
def salva_fondi(anno: int, importi: dict[int, int], *, utente: Any) -> None:
    """`importi`: tipo di evento -> centesimi."""
    if not permessi.e_segreteria(utente):
        raise RegolaViolata("Può farlo solo la segreteria.")
    presenti = {
        f.tipo_id: f for f in FondoGestione.objects.select_for_update().filter(anno_scout=anno)
    }
    for tipo_id, centesimi in importi.items():
        fondo = presenti.get(tipo_id)
        if (fondo.importo_cent if fondo else 0) == centesimi:
            continue
        fondo, _ = FondoGestione.objects.update_or_create(
            anno_scout=anno, tipo_id=tipo_id, defaults={"importo_cent": centesimi}
        )
        registra("fondo_gestione.salvato", fondo, utente=utente, anno=anno, importo_cent=centesimi)


@transaction.atomic
def salva_dati_segreteria(evento: Evento, importi: dict[str, int], *, utente: Any) -> None:
    if not permessi.e_segreteria(utente):
        raise RegolaViolata("Può farlo solo la segreteria.")
    dati, _ = DatiSegreteria.objects.update_or_create(evento=evento, defaults=importi)
    registra("bilancio.dati_segreteria", evento, utente=utente, importi=importi)


def impedimento_unione(origine: Evento) -> str:
    """Per `eventi.services.unisci`: un evento con un bilancio iniziato non si unisce."""
    for bilancio in blocca(origine):
        if bilancio.compilatore_id or bilancio.righe.exists() or bilancio.entrate.exists():  # type: ignore[attr-defined]
            return "Il bilancio di questo evento è già iniziato: non si può unire a un altro."
    return ""


def capo_trattenuto(capo: Capo) -> bool:
    """Capicampo, delegati e compilatori di bilanci inviati, per dieci anni (A-08)."""
    return (
        Bilancio.objects.filter(
            inviato_il__isnull=False, evento__al__gte=inizio(anno_scout() - ANNI_CONSERVAZIONE)
        )
        .filter(
            Q(compilatore=capo)
            | Q(evento__capicampo__capo=capo)
            | Q(evento__capicampo__deleghe__delegato=capo)
        )
        .exists()
    )


def nomi_capi(chiavi: set[int]) -> dict[int, str]:
    return {c.pk: c.nome_completo for c in Capo.objects.filter(pk__in=chiavi)}
