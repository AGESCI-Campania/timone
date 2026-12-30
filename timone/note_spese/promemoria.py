"""Promemoria ai capi e riepilogo a chi lavora le note (D-25). Li esegue lo scheduler.

Prima si scrive nel database che l'avviso è partito, poi l'avviso parte alla conferma della
transazione: se lo scheduler si ferma a metà se ne può perdere uno, mai mandarne due.
"""

import datetime
import logging
from typing import Any

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from timone.core.denaro import in_euro
from timone.core.storico import registra

from .anticipi import _NOTA_FINITA, stessa_occasione
from .compiti import da_lavorare
from .interfacce import piattaforma
from .models import Anticipo, Impostazioni, NotaSpese, Promemoria, Stato, StatoAnticipo

log = logging.getLogger("timone.note_spese")

DALLE_ORE = 8  # nessun avviso di notte
OGNI_GIORNI = 7
_DAL_CAPO = (Stato.DA_INTEGRARE, Stato.DA_CONFERMARE)


def ultimi_giorni(giorno: datetime.date) -> bool:
    """Dal 16 al 30 settembre: gli ultimi quindici giorni dell'anno scout."""
    return giorno.month == 9 and giorno.day > 15


# --- Promemoria ai capi -------------------------------------------------------------------


def _note(entro: datetime.date) -> dict[int, list[str]]:
    """Note che aspettano il capo almeno da quel giorno."""
    voci: dict[int, list[str]] = {}
    note = (
        NotaSpese.objects.filter(
            Q(stato=Stato.BOZZA, creata_il__date__lte=entro)
            | Q(stato__in=_DAL_CAPO, rilievo_il__date__lte=entro),
            capo__isnull=False,
        )
        .select_related("evento")
        .order_by("creata_il")
    )
    che_fare = {
        Stato.BOZZA: "è ancora in bozza, completala e inviala",
        Stato.DA_INTEGRARE: "aspetta un nuovo giustificativo",
        Stato.DA_CONFERMARE: "aspetta la tua conferma",
    }
    for nota in note:
        voci.setdefault(nota.capo_id or 0, []).append(
            f"- {nota} per «{nota.evento}»: {che_fare[Stato(nota.stato)]}."
        )
    return voci


def _anticipi(entro: datetime.date) -> dict[int, list[str]]:
    """Anticipi aperti. Se la nota è già in lavorazione il capo ha fatto la sua parte."""
    voci: dict[int, list[str]] = {}
    anticipi = Anticipo.objects.filter(
        stato=StatoAnticipo.EROGATO, capo__isnull=False, erogato_il__lte=entro
    ).select_related("evento", "nota")
    for anticipo in anticipi.order_by("erogato_il", "pk"):
        inizio = f"- {anticipo} di {in_euro(anticipo.importo)} per «{anticipo.evento}»: "
        if anticipo.nota:
            if anticipo.nota.stato != Stato.LIQUIDATA:
                continue
            testo = f"restano da restituire {in_euro(anticipo.da_restituire)}."
        else:
            inviate = NotaSpese.objects.filter(numero__isnull=False, **stessa_occasione(anticipo))
            if inviate.exclude(stato__in=_NOTA_FINITA).exists():
                continue
            testo = "è ancora aperto, dopo l'evento compila la nota spese."
        voci.setdefault(anticipo.capo_id or 0, []).append(inizio + testo)
    return voci


@transaction.atomic
def _manda(utente: Any, voci: list[str], oggi: datetime.date, ogni: int) -> bool:
    Promemoria.objects.get_or_create(utente=utente)
    ultimo = Promemoria.objects.select_for_update().get(utente=utente)
    if ultimo.giorno and (oggi - ultimo.giorno).days < ogni:
        return False
    ultimo.giorno = oggi
    ultimo.save()
    testo = "\n".join(voci)
    if ultimi_giorni(oggi):
        testo += (
            "\n\nL'anno scout finisce il 30 settembre: dopo, quando la segreteria lo chiude, le note "
            "in bozza non si possono più inviare."
        )
    piattaforma().avvisa(
        [utente],
        "Hai note spese o anticipi da completare",
        testo,
        "/note-spese/",
        "note_promemoria",
    )
    return True


def promemoria() -> int:
    """Ogni sette giorni, e ogni giorno dal 16 al 30 settembre: un solo avviso con tutte le voci."""
    if timezone.localtime().hour < DALLE_ORE:
        return 0
    oggi = timezone.localdate()
    ogni = 1 if ultimi_giorni(oggi) else OGNI_GIORNI
    entro = oggi if ogni == 1 else oggi - datetime.timedelta(days=OGNI_GIORNI)
    voci = _note(entro)
    for capo, altre in _anticipi(entro).items():
        voci.setdefault(capo, []).extend(altre)
    mandati = 0
    for capo, righe in voci.items():
        utente = piattaforma().utente_del_capo(capo)
        if utente is None or not utente.is_active:
            continue
        try:
            mandati += _manda(utente, righe, oggi, ogni)
        except Exception as errore:  # un utente non deve fermare gli altri
            log.error("Promemoria non mandato (utente %s): %s", utente.pk, type(errore).__name__)
    return mandati


# --- Riepilogo ----------------------------------------------------------------------------


@transaction.atomic
def cambia_riepilogo(utente: Any, *, giorni: list[int], ora: int) -> None:
    if not piattaforma().e_amministratore(utente):
        raise PermissionDenied
    Impostazioni.correnti()
    impostazioni = Impostazioni.objects.select_for_update().get(pk=1)
    prima = [impostazioni.riepilogo_giorni, impostazioni.riepilogo_ora]
    dopo = [sorted(set(giorni)), ora]
    if prima != dopo:
        impostazioni.riepilogo_giorni, impostazioni.riepilogo_ora = sorted(set(giorni)), ora
        impostazioni.save()
        registra(
            "note.riepilogo",
            impostazioni,
            utente=utente,
            descrizione="Giorni e ora del riepilogo modificati",
            prima=prima,
            dopo=dopo,
        )


@transaction.atomic
def riepilogo() -> int:
    """Nei giorni scelti, dopo l'ora scelta, una volta sola; niente email se non aspetta nulla."""
    Impostazioni.correnti()
    impostazioni = Impostazioni.objects.select_for_update().get(pk=1)
    adesso = timezone.localtime()
    if (
        adesso.weekday() not in impostazioni.riepilogo_giorni
        or adesso.hour < impostazioni.riepilogo_ora
        or impostazioni.riepilogo_inviato_il == adesso.date()
    ):
        return 0
    impostazioni.riepilogo_inviato_il = adesso.date()
    impostazioni.save(update_fields=["riepilogo_inviato_il"])
    p = piattaforma()
    destinatari = {u.pk: u for u in [*p.utenti_segreteria(), *p.utenti_che_autorizzano()]}
    mandati = 0
    for utente in destinatari.values():
        if voci := list(da_lavorare(utente)):
            p.avvisa(
                [utente],
                "Note spese: che cosa ti aspetta",
                "\n".join(f"- {v.etichetta}: {v.numero}" for v in voci),
                "/note-spese/da-lavorare/",
                "note_riepilogo",
            )
            mandati += 1
    return mandati
