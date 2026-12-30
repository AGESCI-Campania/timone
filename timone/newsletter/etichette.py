"""Etichette degli iscritti e filtri dei segmenti (D-49, D-51). Funzioni pure, tranne `filtri_di`.

La branca c'è solo per chi è attivo: ogni segmento la richiede, così chi non è più censito e chi
Timone non conosce restano fuori anche dai pubblici senza criteri.
"""

from itertools import product
from typing import Any

from django.core.exceptions import ValidationError

from timone.anagrafica.models import TipoIncarico
from timone.core.anno import anno_scout
from timone.organizzazione.models import Gruppo, Zona
from timone.pubblici.criteri import CORRENTE
from timone.pubblici.models import Destinatari, Pubblico

# Il piano ne ammette 10 per persona; finché non è verificato Timone resta a 5 (V-24)
NOSTRE = ("zona", "gruppo", "branca", "anno", "incarico")
BRANCA = {Destinatari.CAPI.value: "Adulti", Destinatari.RS.value: "Branca R/S"}

VALORI_PER_ELENCO = 50
VOCI_PER_SEGMENTO = 200


def valore(testo: str) -> str:
    """Negli elenchi dei filtri la virgola separa i valori."""
    return " ".join(testo.replace(",", " ").split())


def componi(
    destinatari: str,
    *,
    gruppo: Gruppo | None,
    anno: int | None,
    attivo: bool,
    incarico: TipoIncarico | None = None,
) -> dict[str, str]:
    """Solo quelle con un valore: su OneSignal un'etichetta vuota non esiste."""
    tutte = {
        "zona": valore(gruppo.zona.nome) if gruppo and gruppo.zona else "",
        "gruppo": valore(gruppo.ordinale) if gruppo else "",
        "branca": BRANCA[destinatari] if attivo else "",
        "anno": str(anno or ""),
        "incarico": incarico.codice if incarico else "",
    }
    return {nome: v for nome, v in tutte.items() if v}


# --- Filtri ---------------------------------------------------------------------


def _valori(campo: str, scelti: list) -> list[str]:
    if campo == "anno":
        return sorted({str(anno_scout() if v == CORRENTE else v) for v in scelti})
    colonna: tuple[Any, str] = {
        "zona": (Zona, "nome"),
        "gruppo": (Gruppo, "ordinale"),
        "incarico": (TipoIncarico, "codice"),
    }[campo]
    modello, nome = colonna
    trovati = modello.objects.filter(pk__in=scelti).values_list(nome, flat=True)
    return sorted({valore(v) for v in trovati})


def _filtro(campo: str, valori: list[str]) -> dict[str, str]:
    if len(valori) == 1:
        return {"field": "tag", "key": campo, "relation": "=", "value": valori[0]}
    return {"field": "tag", "key": campo, "relation": "in_array", "value": ",".join(valori)}


def filtri_di(pubblico: Pubblico) -> list[dict[str, str]]:
    """I criteri nella lingua di OneSignal, dove non ci sono parentesi: ciò che vale per tutti si
    ripete in ogni alternativa. Oltre i limiti lo spiega, senza troncare."""
    rami: list[list[dict[str, str]]] = []
    for blocco in pubblico.criteri.get("blocchi", []) or [{}]:
        parti = [[_filtro("branca", [BRANCA[pubblico.destinatari]])]]
        for campo, scelti in blocco.items():
            valori = _valori(campo, scelti)
            if not valori:
                raise ValidationError(
                    f"Un criterio del pubblico «{pubblico.nome}» non esiste più: correggi il pubblico."
                )
            parti.append(
                [
                    _filtro(campo, valori[i : i + VALORI_PER_ELENCO])
                    for i in range(0, len(valori), VALORI_PER_ELENCO)
                ]
            )
        rami += [list(ramo) for ramo in product(*parti)]
    filtri: list[dict[str, str]] = []
    for ramo in rami:
        if filtri:
            filtri.append({"operator": "OR"})
        filtri += ramo
    if len(filtri) > VOCI_PER_SEGMENTO:
        raise ValidationError(
            f"Il pubblico «{pubblico.nome}» è troppo complesso per OneSignal: servirebbero "
            f"{len(filtri)} condizioni e il massimo è {VOCI_PER_SEGMENTO}. Riduci i gruppi o le "
            "alternative, oppure dividilo in due pubblici."
        )
    return filtri


def corrisponde(filtri: list[dict[str, str]], etichette: dict[str, str]) -> bool:
    """Come OneSignal: E dentro ogni alternativa, O fra le alternative."""
    ramo = True
    for filtro in filtri:
        if "operator" in filtro:
            if ramo:
                return True
            ramo = True
        else:
            ramo = ramo and etichette.get(filtro["key"], "") in filtro["value"].split(",")
    return ramo
