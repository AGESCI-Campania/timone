"""Client del contratto `INTEGRAZIONE-RUOLI.md` versione 1 (linee guida).

Niente si salva: né database, né cache, né log. Qualunque risposta che non rispetta il contratto vale
come «non disponibile», mai come «nessun ruolo».
"""

import logging
from dataclasses import dataclass
from datetime import date
from typing import Any

from .configurazione import Piattaforma
from .rete import RispostaNonValida, chiedi

log = logging.getLogger("timone.ruoli_piattaforme")

VERSIONE = 1
SECONDI = 3.0
MASSIMO = 256 * 1024
TESTO_MASSIMO = 200


class NonDisponibile(Exception):
    """La piattaforma non risponde, è in manutenzione o ha risposto fuori contratto."""


@dataclass(frozen=True)
class RuoloLocale:
    etichetta: str
    da_sestante: bool
    ambito: str
    dal: date | None
    al: date | None


@dataclass(frozen=True)
class Esito:
    trovata: bool
    ambigua: bool = False
    per_email: bool = False
    attiva: bool = True
    ruoli: tuple[RuoloLocale, ...] = ()


def _esige(condizione: bool, motivo: str) -> None:
    if not condizione:
        raise RispostaNonValida(motivo)


def _testo(valore: Any, *, facoltativo: bool = False) -> str:
    if valore is None and facoltativo:
        return ""
    _esige(isinstance(valore, str) and 0 < len(valore) <= TESTO_MASSIMO, "testo non valido")
    return valore


def _data(valore: Any) -> date | None:
    if valore is None:
        return None
    _esige(isinstance(valore, str) and len(valore) == 10, "data non valida")
    try:
        return date.fromisoformat(valore)
    except ValueError:
        raise RispostaNonValida("data non valida") from None


def _ruolo(dati: Any) -> RuoloLocale:
    _esige(isinstance(dati, dict), "ruolo non valido")
    _testo(dati.get("codice"))
    _esige(dati.get("origine") in ("locale", "sestante"), "origine non valida")
    return RuoloLocale(
        etichetta=_testo(dati.get("etichetta")),
        da_sestante=dati["origine"] == "sestante",
        ambito=_testo(dati.get("ambito"), facoltativo=True),
        dal=_data(dati.get("dal")),
        al=_data(dati.get("al")),
    )


def _interpreta(dati: Any, piattaforma: Piattaforma, uid: str) -> Esito:
    """I campi che non si conoscono si ignorano (contratto § 7)."""
    _esige(isinstance(dati, dict), "forma non valida")
    versione = dati.get("versione")
    _esige(type(versione) is int and versione == VERSIONE, "versione diversa")
    _esige(dati.get("piattaforma") == piattaforma.codice, "ha risposto un'altra piattaforma")
    persone = dati.get("persone")
    _esige(
        isinstance(persone, list) and len(persone) == 1 and isinstance(persone[0], dict),
        "numero di persone diverso",
    )
    persona = persone[0]
    _esige(persona.get("uid") == uid, "persona diversa da quella chiesta")
    esito, per = persona.get("esito"), persona.get("riconosciuta_per")
    attiva, ruoli = persona.get("attiva"), persona.get("ruoli")
    _esige(isinstance(ruoli, list), "ruoli non validi")
    if esito in ("non_trovata", "ambigua"):
        _esige(per is None and attiva is None and not ruoli, "esito incoerente")
        return Esito(trovata=False, ambigua=esito == "ambigua")
    _esige(esito == "trovata", "esito sconosciuto")
    _esige(per in ("uid", "email") and isinstance(attiva, bool), "esito incoerente")
    _esige(attiva or not ruoli, "ruoli di un account disattivato")
    return Esito(
        trovata=True,
        per_email=per == "email",
        attiva=attiva,
        ruoli=tuple(_ruolo(r) for r in ruoli),
    )


def ruoli_di(piattaforma: Piattaforma, *, uid: str, email: str) -> Esito:
    """I ruoli di una persona, letti adesso. Solleva `NonDisponibile`."""
    try:
        _esige(not piattaforma.problema, piattaforma.problema)
        stato, dati = chiedi(
            "POST",
            piattaforma.indirizzo,
            secondi=SECONDI,
            massimo=MASSIMO,
            headers={"Authorization": f"Bearer {piattaforma.token}"},
            json={"persone": [{"uid": uid, "email": email}]},
        )
        _esige(stato == 200, f"stato {stato}")
        return _interpreta(dati, piattaforma, uid)
    except RispostaNonValida as errore:
        # Mai la persona né la risposta: solo la piattaforma e il motivo
        log.warning("Ruoli di %s non disponibili: %s", piattaforma.codice, errore)
        raise NonDisponibile from None
