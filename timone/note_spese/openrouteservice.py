"""Client di OpenRouteService (D-20): distanza stradale e ricerca delle località estere.

Riceve solo coordinate e, per l'estero, il nome della località: mai targhe o persone. Se non
risponde solleva `ServizioNonDisponibile`: mai un valore indovinato.
"""

import logging
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

import httpx

from timone.core.configurazione import segreto

log = logging.getLogger("timone.note_spese")

BASE = "https://api.openrouteservice.org"
FONTE = "OpenRouteService"
ATTESA = httpx.Timeout(8.0, connect=4.0)


class ServizioNonDisponibile(Exception):
    """Messaggio per l'utente."""


@dataclass(frozen=True)
class LocalitaTrovata:
    nome: str
    stato: str
    latitudine: Decimal
    longitudine: Decimal


def _chiama(metodo: str, percorso: str, **parametri: Any) -> Any:
    chiave = segreto("distanze_chiave")
    if not chiave:
        raise ServizioNonDisponibile("Il calcolo delle distanze non è ancora attivo.")
    try:
        with httpx.Client(timeout=ATTESA, headers={"Authorization": chiave}) as client:
            risposta = client.request(metodo, BASE + percorso, **parametri)
            risposta.raise_for_status()
            return risposta.json()
    except httpx.HTTPStatusError as errore:
        log.warning("OpenRouteService ha risposto %s", errore.response.status_code)
    except (httpx.HTTPError, ValueError) as errore:
        log.warning("OpenRouteService non raggiungibile: %s", type(errore).__name__)
    raise ServizioNonDisponibile("Il servizio che calcola le distanze non risponde.")


def distanza_km(partenza: Any, arrivo: Any) -> Decimal:
    """Chilometri su strada, con una cifra decimale. Gli argomenti hanno latitudine e longitudine."""
    dati = _chiama(
        "POST",
        "/v2/directions/driving-car/json",
        json={
            "coordinates": [
                [float(p.longitudine), float(p.latitudine)] for p in (partenza, arrivo)
            ],
            # Il centro di un comune può essere lontano da una strada: nessun limite di ricerca
            "radiuses": [-1, -1],
            "instructions": False,
            "geometry": False,
        },
    )
    try:
        metri = Decimal(str(dati["routes"][0]["summary"]["distance"]))
        km = (metri / 1000).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    except KeyError, IndexError, TypeError, InvalidOperation:
        raise ServizioNonDisponibile(
            "Non esiste un percorso in auto fra queste località."
        ) from None
    if not 0 < km < 100_000:
        raise ServizioNonDisponibile("Non esiste un percorso in auto fra queste località.")
    return km


def cerca_estero(nome: str) -> list[LocalitaTrovata]:
    """Città fuori dall'Italia con quel nome, al massimo cinque."""
    dati = _chiama(
        "GET", "/geocode/search", params={"text": nome, "layers": "locality", "size": 10}
    )
    trovate = []
    try:
        for voce in dati["features"]:
            proprieta = voce["properties"]
            if proprieta.get("country_a") == "ITA" or not proprieta.get("country"):
                continue
            longitudine, latitudine = (
                Decimal(str(v)).quantize(Decimal("0.000001"))
                for v in voce["geometry"]["coordinates"][:2]
            )
            trovate.append(
                LocalitaTrovata(
                    str(proprieta["name"])[:150],
                    str(proprieta["country"])[:100],
                    latitudine,
                    longitudine,
                )
            )
    except KeyError, TypeError, ValueError, InvalidOperation:
        raise ServizioNonDisponibile(
            "Il servizio delle distanze ha dato una risposta non valida."
        ) from None
    return trovate[:5]
