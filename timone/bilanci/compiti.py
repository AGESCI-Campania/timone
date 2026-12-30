"""Le voci di eventi e bilanci fra le cose da fare della pagina iniziale."""

from collections.abc import Iterator
from typing import Any

from django.urls import reverse
from django.utils import timezone

from timone.accounts.permessi import e_capo, e_segreteria
from timone.core.cose_da_fare import CosaDaFare
from timone.eventi.models import DelegaEvento, Evento
from timone.eventi.visibilita import visibili

from .transizioni import e_compilatore, fase_corrente, fasi


def da_fare(utente: Any) -> Iterator[CosaDaFare]:
    if e_capo(utente):
        miei = visibili(utente).filter(
            bilanci__compilatore=utente.capo_id, bilanci__inviato_il__isnull=True
        )
        for evento in miei.distinct().prefetch_related("bilanci"):
            corrente = fase_corrente(*fasi(evento))
            if corrente and e_compilatore(utente, corrente):
                scadenza = corrente.scadenza
                yield CosaDaFare(
                    f"{corrente.get_fase_display()} da compilare: {evento.titolo}",
                    reverse("bilanci:evento", args=[evento.pk]),
                    urgente=bool(scadenza and scadenza < timezone.localdate()),
                )
    if e_segreteria(utente):
        if n := Evento.objects.correnti().filter(convalidato=False).count():  # type: ignore[attr-defined]
            yield CosaDaFare("Eventi da convalidare", reverse("eventi:da_convalidare"), n)
        if n := DelegaEvento.objects.attive().filter(email_da_indicare=True).count():  # type: ignore[attr-defined]
            yield CosaDaFare("Deleghe da sistemare", reverse("eventi:deleghe"), n)
