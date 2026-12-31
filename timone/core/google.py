"""Account di servizio di Google: controllo della chiave e richiesta del token.

Lo usano email, mailing list e copie su Drive, ognuno con il proprio account. Il token si chiede
sempre e solo a `TOKEN_URI`, qualunque cosa ci sia scritto nella chiave.
"""

import json
import re
from collections.abc import Mapping, Sequence
from typing import Any

import httpx
from django.core.exceptions import ValidationError
from django.views.decorators.debug import sensitive_variables
from google.auth.exceptions import TransportError
from google.auth.transport import Request, Response
from google.oauth2 import service_account

TOKEN_URI = "https://oauth2.googleapis.com/token"
_ACCOUNT = re.compile(r"[a-z0-9][a-z0-9.-]*@[a-z0-9.-]+\.gserviceaccount\.com")
# Il resto del file non serve: non si conserva
_CAMPI = ("type", "client_email", "private_key", "private_key_id", "client_id", "token_uri")


class _Risposta(Response):
    """Una risposta di httpx come la vuole google-auth."""

    def __init__(self, risposta: httpx.Response) -> None:
        self._risposta = risposta

    @property
    def status(self) -> int:
        return self._risposta.status_code

    @property
    def headers(self) -> Mapping[str, str]:
        return self._risposta.headers

    @property
    def data(self) -> bytes:
        return self._risposta.content


class Trasporto(Request):
    """google-auth su httpx, per non aggiungere un'altra libreria HTTP."""

    def __init__(self, http: httpx.Client) -> None:
        self._http = http

    def __call__(
        self,
        url: str,
        method: str = "GET",
        body: Any = None,
        headers: Any = None,
        timeout: Any = None,
        **kwargs: Any,
    ) -> _Risposta:
        try:
            return _Risposta(self._http.request(method, url, content=body, headers=headers))
        except httpx.HTTPError:
            raise TransportError("rete") from None


@sensitive_variables()
def leggi_chiave(testo: str) -> dict[str, str]:
    """I soli campi utili del file JSON scaricato da Google. I messaggi non ne ripetono il contenuto."""
    try:
        dati = json.loads(testo)
    except ValueError, RecursionError:
        dati = None
    if not isinstance(dati, dict):
        raise ValidationError("Non è il file JSON della chiave scaricato da Google Cloud.")
    if dati.get("type") != "service_account":
        raise ValidationError("Non è la chiave di un account di servizio.")
    chiave = {nome: dati[nome] for nome in _CAMPI if isinstance(dati.get(nome), str)}
    mancanti = [n for n in ("client_email", "private_key", "token_uri") if not chiave.get(n)]
    if mancanti:
        raise ValidationError(f"Nella chiave manca: {', '.join(mancanti)}. Scaricane una nuova.")
    if chiave["token_uri"] != TOKEN_URI:
        raise ValidationError("L'indirizzo per l'accesso scritto nella chiave non è di Google.")
    chiave["client_email"] = chiave["client_email"].strip().lower()
    if not _ACCOUNT.fullmatch(chiave["client_email"]):
        raise ValidationError("L'indirizzo dell'account di servizio non è di Google Cloud.")
    try:
        service_account.Credentials.from_service_account_info(chiave)
    except Exception:
        raise ValidationError("La chiave privata non si legge: scaricane una nuova.") from None
    return chiave


@sensitive_variables()
def scrivi_chiave(chiave: dict[str, str]) -> str:
    """Il testo da cifrare e conservare."""
    return json.dumps(chiave)


@sensitive_variables()
def credenziali(
    chiave: str, ambiti: Sequence[str], persona: str | None = None
) -> service_account.Credentials:
    """`persona` = casella a nome della quale agire, solo con la delega a livello di dominio.

    Solleva ValueError, TypeError o un errore di google-auth se la chiave manca o non è valida.
    """
    return service_account.Credentials.from_service_account_info(
        {**json.loads(chiave), "token_uri": TOKEN_URI}, scopes=list(ambiti), subject=persona
    )


@sensitive_variables()
def token(http: httpx.Client, chiave: str, ambiti: Sequence[str]) -> str:
    """Un token nuovo, mai salvato, senza delega di dominio."""
    accesso = credenziali(chiave, ambiti)
    accesso.refresh(Trasporto(http))
    return accesso.token or ""
