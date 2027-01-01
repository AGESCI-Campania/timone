"""Lettura di una risposta JSON entro un tempo e una dimensione massimi."""

import json
import time
from typing import Any

import httpx


class RispostaNonValida(Exception):
    """Troppo lenta, troppo grande o non JSON. Il messaggio non contiene mai la risposta."""


def chiedi(
    metodo: str, indirizzo: str, *, secondi: float, massimo: int, **opzioni: Any
) -> tuple[int, Any]:
    """-> (stato, JSON). Il limite di tempo di httpx vale per ogni lettura: qui vale per tutto.

    I redirect non si seguono: porterebbero il token altrove.
    """
    scadenza = time.monotonic() + secondi
    try:
        with (
            httpx.Client(timeout=secondi, follow_redirects=False, trust_env=False) as client,
            client.stream(metodo, indirizzo, **opzioni) as risposta,
        ):
            pezzi, totale = [], 0
            for pezzo in risposta.iter_bytes():
                totale += len(pezzo)
                if totale > massimo:
                    raise RispostaNonValida("troppo grande")
                if time.monotonic() > scadenza:
                    raise RispostaNonValida("troppo lenta")
                pezzi.append(pezzo)
            if time.monotonic() > scadenza:
                raise RispostaNonValida("troppo lenta")
            stato = risposta.status_code
    except (httpx.HTTPError, httpx.InvalidURL) as errore:
        raise RispostaNonValida(type(errore).__name__) from None
    try:
        return stato, json.loads(b"".join(pezzi)) if pezzi else None
    except ValueError, RecursionError:
        if stato == 200:
            raise RispostaNonValida("non è JSON") from None
        return stato, None
