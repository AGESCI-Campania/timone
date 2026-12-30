"""Rimborsi chilometrici (D-20): fascia, tariffa e importo delle righe auto.

Le regole sono quelle di segreteria-hirpinia. L'Allegato A di carta non va usato come riferimento
per la fascia oltre i 200 km: la sua cella H25 vale sempre 0 e azzera il rimborso.
"""

import datetime
from decimal import Decimal

from django.db.models import Q
from django.utils import timezone

from timone.core.denaro import arrotonda

from . import openrouteservice
from .models import CategoriaSpesa, NotaSpese, RigaSpesa, TariffaChilometrica

SOGLIA_KM = Decimal(200)
SOGLIA_OCCUPANTI = 3
MAX_ANDATA_RITORNO = 2

Fascia = TariffaChilometrica.Fascia
Calcolo = CategoriaSpesa.Calcolo


def fascia_per(occupanti: int, km: Decimal) -> str:
    """Tre o più occupanti: sempre la più alta. Altrimenti 200 km compresi, su tutti i km."""
    if occupanti >= SOGLIA_OCCUPANTI:
        return Fascia.TRE_O_PIU
    return Fascia.BREVE if km <= SOGLIA_KM else Fascia.LUNGA


def tariffa(fascia: str, giorno: datetime.date) -> int | None:
    """Centesimi al km validi quel giorno. None se non c'è una tariffa: non si indovina."""
    return (
        TariffaChilometrica.objects.filter(fascia=fascia, dal__lte=giorno)
        .filter(Q(al__isnull=True) | Q(al__gte=giorno))
        .order_by("-dal")
        .values_list("centesimi_km", flat=True)
        .first()
    )


def congela_distanza(riga: RigaSpesa, km: Decimal | None) -> None:
    """Da qui in poi la distanza della riga non si chiede più al servizio esterno."""
    riga.distanza_km = km
    riga.distanza_fonte = openrouteservice.FONTE if km is not None else ""
    riga.distanza_il = timezone.now() if km is not None else None


def _applica(riga: RigaSpesa, fascia: str) -> None:
    riga.fascia = fascia
    riga.centesimi_km = tariffa(fascia, riga.data) if fascia else None
    if riga.importo_a_mano:
        return
    if riga.centesimi_km is None or riga.km is None:
        nuovo = None
    else:
        nuovo = arrotonda(riga.km * riga.centesimi_km)
    if (
        riga.nota.numero
        and riga.importo is not None
        and nuovo != riga.importo
        and not riga.corretta
    ):
        riga.importo_originale, riga.corretta = riga.importo, True  # correzione dopo l'invio
    riga.importo = nuovo


def ricalcola(nota: NotaSpese) -> None:
    """Ricalcola tutte le righe auto della nota; chi chiama ha già bloccato la nota.

    Andata e ritorno: fascia dai km totali e dagli occupanti del tratto più lungo (a parità di
    distanza, il numero maggiore). Se manca la distanza di un tratto la fascia non si sa e nessuno
    dei due ha un importo. Altri spostamenti: ogni tratta da sola, gli occupanti non contano.
    """
    righe = list(
        nota.righe.exclude(categoria__calcolo=Calcolo.DOCUMENTO)
        .select_related("categoria", "nota")
        .prefetch_related("passeggeri")
    )
    viaggio = [r for r in righe if r.categoria.calcolo == Calcolo.ANDATA_RITORNO]
    fascia_viaggio = ""
    if viaggio and all(r.km is not None for r in viaggio):
        distanze = [r.km or Decimal(0) for r in viaggio]
        occupanti = max(
            r.occupanti for r, km in zip(viaggio, distanze, strict=True) if km == max(distanze)
        )
        fascia_viaggio = fascia_per(occupanti, sum(distanze, Decimal(0)))
    for riga in righe:
        if riga.categoria.calcolo == Calcolo.ANDATA_RITORNO:
            _applica(riga, fascia_viaggio)
        else:
            _applica(riga, fascia_per(1, riga.km) if riga.km is not None else "")
        riga.save()
