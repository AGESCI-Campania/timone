"""Campi con ricerca: evento, località, capi, beneficiari.

Il server manda le scelte come normali radio o checkbox dentro il modulo, htmx le aggiorna mentre
si scrive: niente JavaScript proprio, e senza htmx basta premere Invio.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from django.http import QueryDict

from . import openrouteservice
from .caricamento import normalizza
from .interfacce import Persona, piattaforma
from .models import Localita

MINIMO = 2
LIMITE = 15


@dataclass(frozen=True)
class Scelta:
    valore: str
    etichetta: str


def _scelta_localita(localita: Localita) -> Scelta:
    return Scelta(str(localita.pk), str(localita))


def _scelta_persona(persona: Persona) -> Scelta:
    dettaglio = f" · {persona.dettaglio}" if persona.dettaglio else ""
    return Scelta(persona.chiave, persona.nome + dettaglio)


def scelta_evento(evento: Any) -> Scelta:
    dettagli = [f"{evento.dal:%d/%m/%Y}" if evento.dal else "", evento.localita]
    if not evento.convalidato:
        dettagli.append("da convalidare")
    return Scelta(str(evento.pk), " · ".join([evento.titolo, *filter(None, dettagli)]))


def _localita(testo: str) -> list[Scelta]:
    cercato = normalizza(testo)
    if len(cercato) < MINIMO:
        return []
    inizio = list(Localita.objects.filter(nome_ricerca__startswith=cercato)[:200])
    inizio.sort(key=lambda x: (x.nome_ricerca != cercato, x.nome_ricerca))
    trovate = inizio[:LIMITE]
    if len(trovate) < LIMITE:
        dentro = Localita.objects.filter(nome_ricerca__contains=cercato).exclude(
            pk__in=[x.pk for x in trovate]
        )
        trovate += dentro[: LIMITE - len(trovate)]
    return [_scelta_localita(x) for x in trovate]


def _eventi(testo: str) -> list[Scelta]:
    eventi = piattaforma().eventi()
    for parola in testo.split():
        eventi = eventi.filter(titolo__icontains=parola)
    return [scelta_evento(e) for e in eventi[:LIMITE]]


CERCA: dict[str, Callable[[str], list[Scelta]]] = {
    "localita": _localita,
    "eventi": _eventi,
    "capi": lambda testo: [_scelta_persona(p) for p in piattaforma().cerca_capi(testo)],
    "beneficiari": lambda testo: [
        _scelta_persona(p) for p in piattaforma().cerca_beneficiari(testo)
    ],
}


def _gia_scelti(tipo: str, valori: list[str]) -> list[Scelta]:
    if tipo in ("capi", "beneficiari"):
        persone = [piattaforma().persona(v) for v in dict.fromkeys(valori)]
        return [
            _scelta_persona(p) for p in persone if p and (tipo != "capi" or "capo-" in p.chiave)
        ]
    pk = [int(v) for v in valori if v.isdecimal() and len(v) < 18]
    if tipo == "localita":
        return [_scelta_localita(x) for x in Localita.objects.filter(pk__in=pk)]
    return [scelta_evento(e) for e in piattaforma().eventi().filter(pk__in=pk)]


def campo(
    tipo: str, nome: str, etichetta: str, dati: QueryDict | None, *, iniziali: Any = ()
) -> dict[str, Any]:
    """Contesto di `_ricerca.html` e `_scelte.html`: prima le voci già scelte, poi quelle trovate."""
    testo = (dati.get(f"cerca_{nome}", "") if dati else "").strip()[:100]
    valori = dati.getlist(nome)[:20] if dati is not None else [str(v) for v in iniziali]
    scelti = _gia_scelti(tipo, valori)
    presi = {s.valore for s in scelti}
    trovate = (
        [s for s in CERCA[tipo](testo) if s.valore not in presi] if len(testo) >= MINIMO else []
    )
    return {
        "tipo": tipo,
        "nome": nome,
        "etichetta": etichetta,
        "testo": testo,
        "scelti": scelti,
        "trovate": trovate,
        "multiplo": tipo == "capi",
        "cercato": len(testo) >= MINIMO,
    }


def persone(dati: QueryDict, nome: str) -> list[Persona]:
    trovate = [piattaforma().persona(v) for v in dict.fromkeys(dati.getlist(nome)[:20])]
    return [p for p in trovate if p]


def cerca_estero(testo: str) -> list[Scelta]:
    """Località estere: si salvano, così la volta dopo si trovano nell'elenco."""
    scelte = []
    for trovata in openrouteservice.cerca_estero(testo):
        localita, _ = Localita.objects.get_or_create(
            nome=trovata.nome,
            stato=trovata.stato,
            latitudine=trovata.latitudine,
            longitudine=trovata.longitudine,
            defaults={"nome_ricerca": normalizza(trovata.nome)},
        )
        scelte.append(_scelta_localita(localita))
    return scelte
