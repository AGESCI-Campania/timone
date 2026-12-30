"""Unico punto che scrive lo storico (A-09)."""

from typing import Any

from django.contrib.contenttypes.models import ContentType
from django.db import models

from .models import Storico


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
