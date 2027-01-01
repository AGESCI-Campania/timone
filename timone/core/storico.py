"""Unico punto che scrive lo storico (A-09)."""

import datetime
from typing import Any

from django.contrib.contenttypes.models import ContentType
from django.db import models
from django.db.models.functions import Cast
from django.utils import timezone

from .anno import inizio, primo_anno_documenti
from .models import Storico

# Un modulo aggiunge qui, da `ready()`, i modelli con una scadenza propria: finché l'oggetto esiste
# le sue voci restano, perché un documento può durare più di dieci anni.
DURANO_QUANTO_L_OGGETTO: list[type[models.Model]] = []


def registra(
    azione: str,
    oggetto: models.Model | None = None,
    *,
    utente: Any = None,
    descrizione: str = "",
    **dettagli: Any,
) -> Storico:
    """Da chiamare nella stessa transazione della modifica. Mai IBAN, chiavi o token.

    `utente` è `request.user`; durante l'impersonificazione porta `utente_reale`.
    """
    if utente is not None and not getattr(utente, "is_authenticated", False):
        utente = None
    return Storico.objects.create(
        azione=azione,
        utente=utente,
        utente_reale=getattr(utente, "utente_reale", None),
        descrizione=descrizione,
        dettagli=dettagli,
        tipo_oggetto=ContentType.objects.get_for_model(oggetto) if oggetto else None,
        id_oggetto=str(oggetto.pk) if oggetto else "",
    )


def di(oggetto: models.Model) -> models.QuerySet[Storico]:
    return Storico.objects.filter(
        tipo_oggetto=ContentType.objects.get_for_model(oggetto), id_oggetto=str(oggetto.pk)
    ).select_related("utente", "utente_reale")


def dimentica(oggetto: models.Model) -> None:
    """Prima di eliminare un documento scaduto (A-08): le sue voci possono contenere nomi."""
    di(oggetto).delete()


def elimina_scaduto() -> int:
    """Dopo dieci anni scout interi, come i documenti contabili (A-08)."""
    limite = timezone.make_aware(
        datetime.datetime.combine(inizio(primo_anno_documenti()), datetime.time())
    )
    voci = Storico.objects.filter(quando__lt=limite)
    for modello in DURANO_QUANTO_L_OGGETTO:
        esistenti = modello._default_manager.values(chiave=Cast("pk", models.CharField()))
        voci = voci.exclude(
            tipo_oggetto=ContentType.objects.get_for_model(modello), id_oggetto__in=esistenti
        )
    quante: int = voci.delete()[0]
    return quante
