"""Le voci degli accessi fra le cose da fare della pagina iniziale."""

from collections.abc import Iterator
from typing import Any

from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from timone.core.cose_da_fare import CosaDaFare

from .models import InvitoSestante, RichiestaAccesso
from .permessi import e_segreteria


def inviti_da_sistemare() -> Any:
    S = InvitoSestante.Stato
    return InvitoSestante.objects.filter(utente__is_active=True).filter(
        Q(stato__in=(S.ERRORE, S.SENZA_TOKEN, S.IN_CORSO))
        | Q(stato=S.INVIATO, scade_il__lte=timezone.now())
    )


def da_fare(utente: Any) -> Iterator[CosaDaFare]:
    if not e_segreteria(utente):
        return
    if n := RichiestaAccesso.objects.filter(stato="APERTA").count():
        yield CosaDaFare("Richieste di accesso da controllare", reverse("accounts:richieste"), n)
    if n := inviti_da_sistemare().count():
        indirizzo = reverse("accounts:utenti") + "?mostra=inviti"
        yield CosaDaFare("Inviti non partiti o scaduti", indirizzo, n)
