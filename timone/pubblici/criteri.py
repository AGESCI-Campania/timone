"""I criteri di un pubblico (D-51): forma del JSON, validazione, descrizione e filtro.

    {"blocchi": [{"zona": [3, 5], "anno": ["CORRENTE"]}, {"gruppo": [12]}]}

Dentro un blocco i criteri valgono tutti insieme (E); fra un blocco e l'altro ne basta uno (O). Più
valori dello stesso criterio sono alternative. Nessun blocco: tutti i destinatari.

La branca non è fra i criteri: la decidono i destinatari, perché capi e R/S non si mescolano (D-73).
"""

from collections.abc import Callable
from typing import Any

from django.core.exceptions import ValidationError
from django.db.models import Exists, OuterRef, Q, QuerySet, Subquery
from django.utils import timezone

from timone.anagrafica.models import Capo, Censimento, Incarico, TipoIncarico
from timone.core.anno import anno_scout, etichetta
from timone.organizzazione.models import Gruppo, Zona

from .models import Destinatari, SocioGiovane

CORRENTE = "CORRENTE"
CAMPI = {"zona": Zona, "gruppo": Gruppo, "anno": None, "incarico": TipoIncarico}
MASSIMO_BLOCCHI = 5


def valida(criteri: Any, destinatari: str) -> None:
    if criteri == {}:
        return
    if not isinstance(criteri, dict) or set(criteri) != {"blocchi"}:
        raise ValidationError("I criteri non sono validi.")
    blocchi = criteri["blocchi"]
    if not isinstance(blocchi, list) or len(blocchi) > MASSIMO_BLOCCHI:
        raise ValidationError(f"Si possono indicare al massimo {MASSIMO_BLOCCHI} alternative.")
    for blocco in blocchi:
        if not isinstance(blocco, dict) or not blocco:
            raise ValidationError("Un'alternativa senza criteri comprenderebbe tutti.")
        for campo, valori in blocco.items():
            _valida_campo(campo, valori, destinatari)


def _valida_campo(campo: str, valori: Any, destinatari: str) -> None:
    if campo not in CAMPI or not isinstance(valori, list) or not valori:
        raise ValidationError("I criteri non sono validi.")
    if campo == "incarico" and destinatari != Destinatari.CAPI:
        raise ValidationError("L'incarico regionale vale solo per i capi.")
    interi = [v for v in valori if type(v) is int]
    if campo == "anno":
        if any(v != CORRENTE and not (type(v) is int and 2000 <= v <= 2100) for v in valori):
            raise ValidationError("L'anno scout non è valido.")
        return
    modello: Any = CAMPI[campo]
    if len(interi) != len(valori) or modello.objects.filter(pk__in=interi).count() != len(
        set(interi)
    ):
        raise ValidationError(f"Un valore di «{campo}» non esiste più.")


def _anni(valori: list) -> list[int]:
    return [anno_scout() if v == CORRENTE else v for v in valori]


def _filtro(blocchi: list[dict], campi: dict[str, Callable[[list], Q]]) -> Q:
    totale = Q()
    for blocco in blocchi:
        condizione = Q()
        for campo, valori in blocco.items():
            condizione &= campi[campo](valori)
        totale |= condizione
    return totale


def seleziona(destinatari: str, criteri: dict) -> QuerySet[Any]:
    """Le persone che soddisfano i criteri: `Capo` oppure `SocioGiovane`."""
    blocchi = criteri.get("blocchi", [])
    if destinatari == Destinatari.RS:
        return SocioGiovane.objects.filter(attivo=True).filter(
            _filtro(
                blocchi,
                {
                    "zona": lambda v: Q(gruppo__zona__in=v),
                    "gruppo": lambda v: Q(gruppo__in=v),
                    "anno": lambda v: Q(anno_scout__in=_anni(v)),
                },
            )
        )
    # Zona, gruppo e anno si leggono tutti dallo stesso censimento, il più recente
    ultimo = Censimento.objects.filter(codice__capo=OuterRef("pk")).order_by("-anno_scout", "-pk")
    incarichi = Incarico.objects.attivi(timezone.localdate()).filter(capo=OuterRef("pk"))
    return (
        Capo.objects.attivi()
        .alias(
            _zona=Subquery(ultimo.values("gruppo__zona")[:1]),
            _gruppo=Subquery(ultimo.values("gruppo")[:1]),
            _anno=Subquery(ultimo.values("anno_scout")[:1]),
        )
        .filter(
            _filtro(
                blocchi,
                {
                    "zona": lambda v: Q(_zona__in=v),
                    "gruppo": lambda v: Q(_gruppo__in=v),
                    "anno": lambda v: Q(_anno__in=_anni(v)),
                    "incarico": lambda v: Q(Exists(incarichi.filter(tipo__in=v))),
                },
            )
        )
    )


def _elenco(voci: list[str]) -> str:
    return voci[0] if len(voci) == 1 else f"{', '.join(voci[:-1])} o {voci[-1]}"


def _nomi(campo: str, valori: list) -> str:
    if campo == "anno":
        return _elenco(["in corso" if v == CORRENTE else etichetta(v) for v in valori])
    modello: Any = CAMPI[campo]
    nomi = {o.pk: str(o) for o in modello.objects.filter(pk__in=valori)}
    return _elenco([nomi.get(v, "(non più presente)") for v in valori])


ETICHETTE = {"zona": "zona", "gruppo": "gruppo", "anno": "anno scout", "incarico": "incarico"}


def descrivi(destinatari: str, criteri: dict) -> str:
    """In italiano: «Capi: zona Hirpinia e anno scout in corso; oppure gruppo Avellino 1»."""
    chi = Destinatari(destinatari).label
    blocchi = [
        " e ".join(f"{ETICHETTE[c]} {_nomi(c, b[c])}" for c in CAMPI if c in b)
        for b in criteri.get("blocchi", [])
    ]
    return f"{chi}: {'; oppure '.join(blocchi)}" if blocchi else f"{chi}: tutti"
