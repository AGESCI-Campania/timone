"""Anno scout (D-08): dal 1° ottobre al 30 settembre, indicato con l'anno di chiusura."""

import datetime

from django.utils import timezone


def anno_scout(giorno: datetime.date | None = None) -> int:
    """2026/27 = 2027. Senza argomento, l'anno scout di oggi (ora italiana)."""
    giorno = giorno or timezone.localdate()
    return giorno.year + 1 if giorno.month >= 10 else giorno.year


def inizio(anno: int) -> datetime.date:
    return datetime.date(anno - 1, 10, 1)


ANNI_DOCUMENTI = 10  # A-08, dalla fine dell'anno scout del documento


def primo_anno_documenti(giorno: datetime.date | None = None) -> int:
    """I documenti contabili degli anni scout precedenti a questo sono scaduti."""
    return anno_scout(giorno) - ANNI_DOCUMENTI


def fine(anno: int) -> datetime.date:
    return datetime.date(anno, 9, 30)


def etichetta(anno: int) -> str:
    return f"{anno - 1}/{anno % 100:02d}"
