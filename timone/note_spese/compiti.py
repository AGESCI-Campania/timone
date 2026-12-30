"""Le voci delle note spese fra le cose da fare della pagina iniziale."""

from collections.abc import Iterator
from typing import Any

from django.urls import reverse

from timone.core.cose_da_fare import CosaDaFare

from .interfacce import piattaforma
from .models import NotaSpese, Stato


def da_fare(utente: Any) -> Iterator[CosaDaFare]:
    p = piattaforma()
    capo = p.capo_id(utente)
    if capo is not None:
        proprie = NotaSpese.objects.filter(capo=capo)
        if n := proprie.filter(stato__in=(Stato.DA_INTEGRARE, Stato.DA_CONFERMARE)).count():
            yield CosaDaFare(
                "Le tue note che aspettano una risposta", reverse("note_spese:panoramica"), n, True
            )
        if n := proprie.filter(stato=Stato.BOZZA).count():
            yield CosaDaFare("Le tue note ancora in bozza", reverse("note_spese:panoramica"), n)
    lavoro = reverse("note_spese:lavoro")
    autorizza = p.titolare_per(utente, p.collegio()) is not None
    if autorizza and (n := NotaSpese.objects.filter(stato=Stato.APPROVATA).count()):
        yield CosaDaFare("Note spese da autorizzare", lavoro, n)
    if p.e_segreteria(utente):
        for etichetta, stati in (
            ("Note spese da verificare", (Stato.INVIATA, Stato.IN_VERIFICA)),
            ("Note spese da pagare", (Stato.AUTORIZZATA,)),
        ):
            if n := NotaSpese.objects.filter(stato__in=stati).count():
                yield CosaDaFare(etichetta, lavoro, n)
        if n := p.eventi_da_convalidare().count():
            yield CosaDaFare("Eventi da convalidare", reverse("note_spese:eventi"), n)
