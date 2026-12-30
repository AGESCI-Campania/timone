"""Promemoria delle scadenze (D-45): 7 giorni e 1 giorno prima, poi ogni settimana dopo."""

import datetime

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from timone.core.notifiche import Avviso, avvisa
from timone.eventi.models import Evento
from timone.eventi.services import pagina

from .models import Bilancio
from .transizioni import destinatari, fase_corrente, fasi

ORA_MINIMA = 8  # niente avvisi di notte


def giorno_dovuto(scadenza: datetime.date, oggi: datetime.date) -> datetime.date | None:
    """L'ultimo giorno di promemoria già arrivato; None se è presto."""
    distanza = (oggi - scadenza).days
    if distanza >= 7:
        return scadenza + datetime.timedelta(days=distanza - distanza % 7)
    if distanza >= -1:
        return scadenza - datetime.timedelta(days=1)
    return scadenza - datetime.timedelta(days=7) if distanza >= -7 else None


def promemoria_scadenze() -> None:
    """Lavoro periodico, ripetibile: se lo scheduler era fermo recupera solo l'ultimo promemoria."""
    adesso = timezone.localtime()
    if adesso.hour < ORA_MINIMA:
        return
    oggi = adesso.date()
    limite = oggi + datetime.timedelta(days=7)
    eventi = (
        Evento.objects.correnti()  # type: ignore[attr-defined]
        .filter(convalidato=True, bilanci__inviato_il__isnull=True)
        .filter(Q(scadenza_preventivo__lte=limite) | Q(scadenza_consuntivo__lte=limite))
        .distinct()
        .prefetch_related("bilanci__compilatore__utente")
    )
    for evento in eventi:
        bilancio = fase_corrente(*fasi(evento))
        if bilancio is None or bilancio.scadenza is None:
            continue
        dovuto = giorno_dovuto(bilancio.scadenza, oggi)
        # Chi ha appena ricevuto l'evento non riceve subito anche un promemoria arretrato
        if dovuto is None or dovuto <= timezone.localdate(evento.creato_il):
            continue
        with transaction.atomic():
            segnato = (
                Bilancio.objects.filter(pk=bilancio.pk, inviato_il__isnull=True)
                .filter(Q(ultimo_promemoria__isnull=True) | Q(ultimo_promemoria__lt=dovuto))
                .update(ultimo_promemoria=oggi)
            )
            if segnato:
                avvisa(destinatari(bilancio), _avviso(evento, bilancio, oggi))


def _avviso(evento: Evento, bilancio: Bilancio, oggi: datetime.date) -> Avviso:
    fase, scadenza = bilancio.get_fase_display().lower(), bilancio.scadenza
    if scadenza < oggi:
        titolo, tempo = f"Il {fase} è in ritardo", f"scadeva il {scadenza:%d/%m/%Y}"
    else:
        titolo, tempo = f"Il {fase} scade a breve", f"scade il {scadenza:%d/%m/%Y}"
    chi = "" if bilancio.compilatore_id else " Nessuno è ancora indicato come compilatore."
    return Avviso(titolo, f"Il {fase} di «{evento.titolo}» {tempo}.{chi}", pagina(evento))
