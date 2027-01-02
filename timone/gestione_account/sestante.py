"""Lettura degli account di Sestante con i permessi della persona collegata (D-79).

Provider separato `timone-account`: codice di autorizzazione con PKCE, nessun rinnovo. Qui ci sono solo
letture, con un elenco chiuso di indirizzi: le API permetterebbero anche modifiche.
"""

import base64
import hashlib
import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from urllib.parse import urlencode

from django.conf import settings
from django.utils.dateparse import parse_datetime

from .rete import RispostaNonValida, chiedi

log = logging.getLogger("timone.gestione_account")

SCOPE = "openid goauthentik.io/api"
PER_PAGINA = 10  # Sestante rimanda sempre anche le foto: pagine più grandi sono lente
SECONDI, SECONDI_ELENCO = 5.0, 15.0
MASSIMO, MASSIMO_ELENCO = 4 * 1024 * 1024, 24 * 1024 * 1024
NOMI_GRUPPI = {
    "admin-multipiattaforma": "Amministratore delle piattaforme",
    "segreteria": "Segreteria regionale",
    "tecnici": "Amministratore tecnico",
    "gestione-utenti": "Gestione degli account",
}


class ErroreSestante(Exception):
    """Sestante non risponde o ha risposto in modo inatteso."""


class AccessoScaduto(Exception):
    """Il token non vale più, oppure la persona non ha più il permesso."""


@dataclass(frozen=True)
class Io:
    uid: str
    gruppi: frozenset[str]


@dataclass(frozen=True)
class Persona:
    pk: int
    uid: str
    nome: str
    email: str
    attiva: bool
    ultimo_accesso: datetime | None
    ruoli_globali: tuple[str, ...]
    consentite: tuple[str, ...] | None  # None = tutte le piattaforme

    def puo_entrare(self, codice: str) -> bool:
        return self.attiva and (self.consentite is None or codice in self.consentite)


@dataclass(frozen=True)
class Pagina:
    persone: tuple[Persona, ...]
    totale: int
    numero: int
    pagine: int


def configurato() -> bool:
    return bool(settings.SESTANTE_ACCOUNT_CLIENT_ID and settings.SESTANTE_ACCOUNT_CLIENT_SECRET)


def _url(percorso: str) -> str:
    return f"{settings.SESTANTE_ORIGINE}{percorso}"


# --- Token --------------------------------------------------------------------------------


def indirizzo_autorizzazione(*, ritorno: str, stato: str, verificatore: str) -> str:
    sfida = base64.urlsafe_b64encode(hashlib.sha256(verificatore.encode()).digest())
    parametri = {
        "client_id": settings.SESTANTE_ACCOUNT_CLIENT_ID,
        "response_type": "code",
        "redirect_uri": ritorno,
        "scope": SCOPE,
        "state": stato,
        "code_challenge": sfida.rstrip(b"=").decode(),
        "code_challenge_method": "S256",
    }
    return f"{_url('/application/o/authorize/')}?{urlencode(parametri)}"


def _credenziali() -> dict[str, str]:
    return {
        "client_id": settings.SESTANTE_ACCOUNT_CLIENT_ID,
        "client_secret": settings.SESTANTE_ACCOUNT_CLIENT_SECRET,
    }


def scambia(*, codice: str, ritorno: str, verificatore: str) -> tuple[str, int]:
    """-> (token, secondi di validità)."""
    try:
        stato, dati = chiedi(
            "POST",
            _url("/application/o/token/"),
            secondi=SECONDI,
            massimo=MASSIMO,
            data={
                "grant_type": "authorization_code",
                "code": codice,
                "redirect_uri": ritorno,
                "code_verifier": verificatore,
                **_credenziali(),
            },
        )
    except RispostaNonValida as errore:
        log.warning("Sestante non ha dato il token: %s", errore)
        raise ErroreSestante from None
    dati = dati if isinstance(dati, dict) else {}
    token, durata = dati.get("access_token"), dati.get("expires_in")
    if stato != 200 or not isinstance(token, str) or not token or type(durata) is not int:
        log.warning("Sestante non ha dato il token: stato %s", stato)
        raise ErroreSestante
    return token, durata


def revoca(token: str) -> None:
    """Un errore non blocca chi sta uscendo: il token scade comunque da solo."""
    try:
        chiedi(
            "POST",
            _url("/application/o/revoke/"),
            secondi=2.0,
            massimo=MASSIMO,
            data={"token": token, **_credenziali()},
        )
    except RispostaNonValida as errore:
        log.warning("Token di Sestante non revocato: %s", errore)


# --- Letture ------------------------------------------------------------------------------


def _leggi(
    token: str,
    percorso: str,
    parametri: list[tuple[str, str]],
    *,
    secondi: float = SECONDI,
    massimo: int = MASSIMO,
) -> Any:
    """Il JSON della risposta; None se l'oggetto non esiste o non è visibile."""
    try:
        stato, dati = chiedi(
            "GET",
            _url(f"/api/v3{percorso}"),
            secondi=secondi,
            massimo=massimo,
            params=parametri,
            headers={"Authorization": f"Bearer {token}"},
        )
    except RispostaNonValida as errore:
        log.warning("Lettura da Sestante non riuscita: %s", errore)
        raise ErroreSestante from None
    if stato in (401, 403):
        raise AccessoScaduto
    if stato == 404:
        return None
    if stato != 200 or not isinstance(dati, dict):
        log.warning("Lettura da Sestante non riuscita: stato %s", stato)
        raise ErroreSestante
    return dati


def _persona(dati: Any) -> Persona:
    """Solo i campi che servono: foto, inviti e altri attributi si scartano subito."""
    try:
        attributi = dati["attributes"] or {}
        consentite = attributi.get("piattaforme_consentite")
        if isinstance(consentite, str):
            consentite = [consentite]
        gruppi = {str(g["name"]) for g in dati.get("groups_obj") or []}
        ruoli = [nome for codice, nome in NOMI_GRUPPI.items() if codice in gruppi]
        if dati["is_superuser"]:
            ruoli.insert(0, "Amministratore di Sestante")
        pk, uid, attiva = dati["pk"], dati["uid"], dati["is_active"]
        if type(pk) is not int or not isinstance(uid, str) or not uid or type(attiva) is not bool:
            raise ValueError
        return Persona(
            pk=pk,
            uid=uid,
            nome=str(dati["name"] or dati["username"]),
            email=str(dati["email"] or ""),
            attiva=attiva,
            ultimo_accesso=parse_datetime(dati.get("last_login") or ""),
            ruoli_globali=tuple(ruoli),
            consentite=None if consentite is None else tuple(str(c) for c in consentite),
        )
    except KeyError, TypeError, ValueError, AttributeError:
        log.warning("Sestante ha risposto con un account in una forma inattesa")
        raise ErroreSestante from None


def io(token: str) -> Io:
    """La persona a cui appartiene il token."""
    dati = _leggi(token, "/core/users/me/", [])
    try:
        utente = dati["user"]
        return Io(str(utente["uid"]), frozenset(str(g["name"]) for g in utente["groups"]))
    except KeyError, TypeError:
        raise ErroreSestante from None


def cerca(token: str, testo: str, *, attivi: bool | None, pagina: int) -> Pagina:
    parametri = [
        ("search", testo),
        ("ordering", "name"),
        ("page", str(pagina)),
        ("page_size", str(PER_PAGINA)),
        ("include_roles", "false"),
        # Solo persone: gli account di servizio non c'entrano
        ("type", "internal"),
        ("type", "external"),
    ]
    if attivi is not None:
        parametri.append(("is_active", "true" if attivi else "false"))
    dati = _leggi(token, "/core/users/", parametri, secondi=SECONDI_ELENCO, massimo=MASSIMO_ELENCO)
    if dati is None:  # pagina oltre l'ultima
        return Pagina((), 0, 1, 1)
    try:
        conto, risultati = dati["pagination"], list(dati["results"])
        totale, numero, pagine = (
            int(conto["count"]),
            int(conto["current"]),
            int(conto["total_pages"]),
        )
    except KeyError, TypeError, ValueError:
        raise ErroreSestante from None
    return Pagina(tuple(_persona(d) for d in risultati), totale, numero, pagine)


def persona(token: str, pk: int) -> Persona | None:
    dati = _leggi(token, f"/core/users/{int(pk)}/", [("include_roles", "false")])
    if dati is None or dati.get("type") not in ("internal", "external"):
        return None
    return _persona(dati)
