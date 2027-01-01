"""Le voci delle note spese fra le cose da fare. `da_lavorare` alimenta anche il riepilogo (D-25)."""

from collections.abc import Iterator
from typing import Any

from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from timone.core.cose_da_fare import CosaDaFare

from .interfacce import piattaforma
from .models import Anticipo, CopiaDrive, NotaSpese, Stato, StatoAnticipo

# Dopo tanti tentativi non riusciti la segreteria va avvisata: non è un guasto di passaggio
TENTATIVI_DA_SEGNALARE = 3
DA_APPROVARE = (Stato.INVIATA, Stato.IN_VERIFICA, Stato.DA_INTEGRARE, Stato.DA_CONFERMARE)


def _autorizza(utente: Any) -> bool:
    """Con tutti i posti vacanti tocca all'amministratore."""
    p = piattaforma()
    collegio = p.collegio()
    return p.titolare_per(utente, collegio) is not None or (
        not collegio.titolari and p.e_amministratore(utente)
    )


def aspettano(utente: Any) -> tuple[Q, Q]:
    """Filtri di note e anticipi che aspettano una mossa di chi guarda, per i numeri della pagina."""
    note: list[Stato] = []
    anticipi = Q(pk__in=())
    if _autorizza(utente):
        note.append(Stato.APPROVATA)
        anticipi |= Q(stato=StatoAnticipo.APPROVATO)
    if piattaforma().e_segreteria(utente):
        note += [Stato.INVIATA, Stato.IN_VERIFICA, Stato.AUTORIZZATA]
        anticipi |= Q(
            stato__in=(
                StatoAnticipo.RICHIESTO,
                StatoAnticipo.IN_VERIFICA,
                StatoAnticipo.AUTORIZZATO,
            )
        ) | Q(stato=StatoAnticipo.EROGATO, nota__stato=Stato.LIQUIDATA)
    return Q(stato__in=note), anticipi


def da_lavorare(utente: Any) -> Iterator[CosaDaFare]:
    """Ciò che aspetta chi autorizza e la segreteria: solo numeri, mai nomi."""
    lavoro = reverse("note_spese:lavoro")
    voci: list[tuple[str, str, Any]] = []
    if _autorizza(utente):
        voci += [
            ("Note spese da autorizzare", lavoro, NotaSpese.objects.filter(stato=Stato.APPROVATA)),
            (
                "Anticipi da autorizzare",
                lavoro,
                Anticipo.objects.filter(stato=StatoAnticipo.APPROVATO),
            ),
        ]
    if piattaforma().e_segreteria(utente):
        aperti = Anticipo.objects.filter(stato=StatoAnticipo.EROGATO)
        voci += [
            (
                "Note spese da verificare",
                lavoro,
                NotaSpese.objects.filter(stato__in=(Stato.INVIATA, Stato.IN_VERIFICA)),
            ),
            (
                "Note spese con l'identità da confermare",
                lavoro,
                NotaSpese.objects.filter(
                    stato__in=DA_APPROVARE,
                    link__aperto_il__isnull=False,
                    link__verificata_il__isnull=True,
                ),
            ),
            ("Note spese da pagare", lavoro, NotaSpese.objects.filter(stato=Stato.AUTORIZZATA)),
            (
                "Anticipi da verificare",
                lavoro,
                Anticipo.objects.filter(
                    stato__in=(StatoAnticipo.RICHIESTO, StatoAnticipo.IN_VERIFICA)
                ),
            ),
            (
                "Anticipi da versare",
                lavoro,
                Anticipo.objects.filter(stato=StatoAnticipo.AUTORIZZATO),
            ),
            (
                "Anticipi da farsi restituire",
                lavoro,
                aperti.filter(nota__stato=Stato.LIQUIDATA),
            ),
            (
                # Chi non è socio non riceve promemoria: ci pensa la segreteria, finito l'evento
                "Anticipi aperti di persone non socie",
                reverse("note_spese:anticipi") + f"?stato={StatoAnticipo.EROGATO}",
                aperti.filter(esterno__isnull=False, nota=None).filter(
                    Q(evento__al__lt=timezone.localdate()) | Q(evento__al=None)
                ),
            ),
            (
                "Copie su Drive non riuscite",
                reverse("note_spese:copie"),
                CopiaDrive.objects.filter(tentativi__gte=TENTATIVI_DA_SEGNALARE),
            ),
        ]
    for etichetta, url, righe in voci:
        if n := righe.count():
            yield CosaDaFare(etichetta, url, n)


def da_fare(utente: Any) -> Iterator[CosaDaFare]:
    p = piattaforma()
    capo = p.capo_id(utente)
    if capo is not None:
        panoramica = reverse("note_spese:panoramica")
        proprie = NotaSpese.objects.filter(capo=capo)
        if n := proprie.filter(stato__in=(Stato.DA_INTEGRARE, Stato.DA_CONFERMARE)).count():
            yield CosaDaFare("Le tue note che aspettano una risposta", panoramica, n, True)
        if n := proprie.filter(stato=Stato.BOZZA).count():
            yield CosaDaFare("Le tue note ancora in bozza", panoramica, n)
        if n := Anticipo.objects.filter(capo=capo, stato=StatoAnticipo.EROGATO).count():
            yield CosaDaFare("I tuoi anticipi ancora aperti", panoramica, n)
    yield from da_lavorare(utente)
