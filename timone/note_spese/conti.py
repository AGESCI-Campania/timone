"""Numeri che il modulo offre agli altri: budget, eventi, conservazione."""

import datetime
from collections.abc import Collection
from typing import Any

from django.db.models import F, Q, Sum
from django.db.models.functions import Coalesce, Greatest
from django.utils import timezone

from timone.core.anno import fine

from .models import Anticipo, NotaSpese, Stato, StatoAnticipo

ANNI_CONSERVAZIONE = 10  # A-08, dalla fine dell'anno scout del documento


def _per_centro(note: Any) -> dict[int, int]:
    return {
        r["centro"]: r["somma"] or 0
        for r in note.order_by().values("centro").annotate(somma=Sum("righe__importo"))
    }


def speso(centri: Collection[int], anno: int) -> dict[int, int]:
    """Note liquidate, nell'anno scout del pagamento (D-17)."""
    return _per_centro(
        NotaSpese.objects.filter(centro__in=centri, stato=Stato.LIQUIDATA, anno_pagamento=anno)
    )


def impegnato(centri: Collection[int], anno: int) -> dict[int, int]:
    """Note approvate o autorizzate, non pagate. Prima del pagamento vale l'anno della spesa."""
    return _per_centro(
        NotaSpese.objects.filter(
            centro__in=centri, stato__in=(Stato.APPROVATA, Stato.AUTORIZZATA), anno_spesa=anno
        )
    )


def impegnato_anticipi(centri: Collection[int], anno: int) -> dict[int, int]:
    """Anticipi erogati e non chiusi (D-23), nell'anno scout in cui il denaro è uscito.

    La parte già scalata da una nota approvata non si ripete: la conta la nota, prima fra
    l'impegnato e poi fra lo speso. Di quella resta impegnato solo ciò che va restituito.
    """
    anticipi = Anticipo.objects.filter(
        centro__in=centri, stato=StatoAnticipo.EROGATO, anno_erogazione=anno
    )
    return {
        r["centro"]: r["somma"] or 0
        for r in anticipi.order_by()
        .values("centro")
        .annotate(somma=Sum(F("importo") - F("scalato")))
    }


def totale_liquidato_evento(evento: Any) -> int:
    """Centesimi delle note già pagate per un evento."""
    note = NotaSpese.objects.filter(evento=evento, stato=Stato.LIQUIDATA)
    return note.aggregate(somma=Sum("righe__importo"))["somma"] or 0


def primo_anno_da_conservare(giorno: datetime.date | None = None) -> int:
    """fine(anno) è il 30 settembre: da ottobre l'anno di dieci anni prima è scaduto (A-08)."""
    giorno = giorno or timezone.localdate()
    primo = giorno.year - ANNI_CONSERVAZIONE
    return primo + 1 if giorno > fine(giorno.year) else primo


def note_da_conservare(giorno: datetime.date | None = None) -> Any:
    """Note inviate per cui non sono passati dieci anni dalla fine dell'anno scout (A-08)."""
    ultimo_anno = Greatest(F("anno_spesa"), Coalesce(F("anno_pagamento"), F("anno_spesa")))
    return (
        NotaSpese.objects.filter(numero__isnull=False)
        .annotate(ultimo_anno=ultimo_anno)
        .filter(ultimo_anno__gte=primo_anno_da_conservare(giorno))
    )


def anticipi_da_conservare(giorno: datetime.date | None = None) -> Any:
    """Stessa regola delle note; un anticipo ancora aperto si conserva comunque."""
    return Anticipo.objects.filter(
        Q(stato=StatoAnticipo.EROGATO) | Q(ultimo_anno__gte=primo_anno_da_conservare(giorno))
    )


def capi_trattenuti(giorno: datetime.date | None = None) -> set[int]:
    """Pk dei capi con note o anticipi da conservare: non vanno anonimizzati."""
    return {
        capo
        for documenti in (note_da_conservare(giorno), anticipi_da_conservare(giorno))
        for capo in documenti.filter(capo__isnull=False).values_list("capo", flat=True)
    }


def capo_trattenuto(capo: Any, giorno: datetime.date | None = None) -> bool:
    return (
        note_da_conservare(giorno).filter(capo=capo).exists()
        or anticipi_da_conservare(giorno).filter(capo=capo).exists()
    )
