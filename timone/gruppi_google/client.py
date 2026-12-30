"""Google Gruppi (D-58): l'unico file che parla con Google. Solo chiamate HTTP, nessuna regola.

Due servizi con un token solo: Admin SDK Directory (gruppi e membri) e Groups Settings
(impostazioni). Il service account agisce con il proprio ruolo Groups Admin, senza delega di dominio.

I messaggi di `ErroreGoogle` li legge l'utente e finiscono negli esiti: mai indirizzi, token, URL o
risposte di Google. Le eccezioni di httpx contengono l'URL, quindi l'indirizzo: si fermano tutte qui.
"""

import contextlib
import json
import logging
import time
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx
from django.conf import settings
from google.auth.exceptions import GoogleAuthError, TransportError
from google.auth.transport import Request, Response
from google.oauth2 import service_account

# httpx scrive nel log, a livello INFO, l'URL di ogni chiamata: conterrebbe gli indirizzi
for _nome in ("httpx", "httpcore"):
    logging.getLogger(_nome).setLevel(logging.WARNING)

AMBITI = (
    "https://www.googleapis.com/auth/admin.directory.group",
    "https://www.googleapis.com/auth/apps.groups.settings",
)
GRUPPI_URL = "https://admin.googleapis.com/admin/directory/v1/groups"
IMPOSTAZIONI_URL = "https://www.googleapis.com/groups/v1/groups"
DIRECTORY = "Admin SDK API"
SETTINGS = "Groups Settings API"
TEMPO_MASSIMO = 20
ATTESE = (1, 2, 4, 8)
ATTESE_BREVI = (1,)  # nelle pagine non si può far aspettare

OWNER, MANAGER, MEMBER = "OWNER", "MANAGER", "MEMBER"
CONSEGNA_TUTTO, CONSEGNA_NESSUNA = "ALL_MAIL", "NONE"

_CREDENZIALI = "Google non accetta le credenziali: controlla la chiave dell'account di servizio."
_NON_RISPONDE = "Google non risponde o ha ricevuto troppe richieste: Timone riproverà da solo."


class ErroreGoogle(Exception):
    """Il messaggio è per l'utente."""


class IndirizzoOccupato(ErroreGoogle):
    def __init__(self) -> None:
        super().__init__("L'indirizzo è già usato su Google: scegline un altro.")


class GruppoSparito(ErroreGoogle):
    def __init__(self) -> None:
        super().__init__("Il gruppo non c'è più su Google e non viene ricreato da solo.")


class GiaMembro(ErroreGoogle):
    pass


class IndirizzoRifiutato(ErroreGoogle):
    pass


@dataclass(frozen=True)
class Gruppo:
    id: str
    indirizzo: str
    descrizione: str = ""


@dataclass(frozen=True)
class Membro:
    id: str
    indirizzo: str
    ruolo: str


# --- Credenziali ------------------------------------------------------------


def configurato() -> bool:
    return bool(settings.GRUPPI_SERVICE_ACCOUNT_JSON or settings.GRUPPI_SERVICE_ACCOUNT_FILE)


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


class _Trasporto(Request):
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


def _chiave() -> dict:
    testo = settings.GRUPPI_SERVICE_ACCOUNT_JSON or Path(
        settings.GRUPPI_SERVICE_ACCOUNT_FILE
    ).read_text(encoding="utf-8")
    return json.loads(testo)


def _token(http: httpx.Client) -> str:
    """Un token nuovo, mai salvato. Senza `subject`: nessuna delega di dominio (D-58)."""
    credenziali = service_account.Credentials.from_service_account_info(
        _chiave(), scopes=list(AMBITI)
    )
    credenziali.refresh(_Trasporto(http))
    return credenziali.token or ""


# --- Riconoscere le risposte --------------------------------------------------


def _gruppo(dati: dict) -> Gruppo:
    return Gruppo(dati["id"], dati["email"].lower(), dati.get("description", ""))


def _membro(dati: dict) -> Membro:
    """Aggiungendo un indirizzo esterno al dominio Google non restituisce l'id: resta vuoto."""
    return Membro(
        dati.get("id", ""), dati.get("email", "").lower(), dati.get("role", MEMBER) or MEMBER
    )


def _motivi(risposta: httpx.Response) -> str:
    """Codici e testo dell'errore, solo per riconoscerlo: mai da mostrare."""
    try:
        errore = risposta.json()["error"]
        voci = [errore.get("message", ""), errore.get("status", "")]
        for elenco in (errore.get("errors"), errore.get("details")):
            voci += [voce.get("reason", "") for voce in elenco or []]
    except Exception:
        return ""
    return " ".join(str(v) for v in voci).lower()


def _negato_per(risposta: httpx.Response, *segni: str) -> bool:
    if risposta.status_code != 403:
        return False
    motivi = _motivi(risposta)
    return any(segno in motivi for segno in segni)


def _attesa_richiesta(risposta: httpx.Response | None) -> float:
    """`Retry-After` in secondi, se c'è; al massimo un minuto."""
    valore = risposta.headers.get("Retry-After", "") if risposta is not None else ""
    return min(int(valore), 60) if valore.isdecimal() else 0


class ClientGruppi:
    """Uno per esecuzione: il token si chiede alla prima chiamata e non si salva."""

    def __init__(
        self,
        dominio: str,
        attese: Sequence[float] = ATTESE,
        trasporto: httpx.BaseTransport | None = None,
    ) -> None:
        self.dominio = dominio
        self.attese = attese
        self._gettone = ""
        self._http = httpx.Client(timeout=TEMPO_MASSIMO, transport=trasporto)

    # --- Trasporto ---

    def _chiedi_token(self) -> str:
        messaggio = _NON_RISPONDE
        for attesa in (*self.attese, None):
            try:
                if token := _token(self._http):
                    return token
                messaggio = _CREDENZIALI
                break
            except TransportError:
                if attesa is not None:
                    time.sleep(attesa)
            except GoogleAuthError, OSError, ValueError, KeyError, TypeError, AttributeError:
                messaggio = _CREDENZIALI
                break
        raise ErroreGoogle(messaggio) from None

    def _chiama(
        self, metodo: str, url: str, *, nuovo: bool = False, **kwargs: Any
    ) -> httpx.Response:
        """La risposta, dopo i nuovi tentativi. A chi chiama restano gli errori che dipendono dalla
        richiesta (400, 403, 404, 409, 412). Con `nuovo` si riprova anche il 404: un gruppo appena
        creato non è subito visibile ovunque."""
        rinnovato = False
        attese = iter(self.attese)
        while True:
            if not self._gettone:
                self._gettone = self._chiedi_token()
            risposta = None
            with contextlib.suppress(httpx.HTTPError):
                risposta = self._http.request(
                    metodo, url, headers={"Authorization": f"Bearer {self._gettone}"}, **kwargs
                )
            if risposta is not None:
                stato = risposta.status_code
                if stato == 401:
                    if rinnovato:
                        raise ErroreGoogle(_CREDENZIALI)
                    rinnovato, self._gettone = True, ""
                    continue
                if _negato_per(risposta, "accessnotconfigured", "service_disabled"):
                    nome = SETTINGS if url.startswith(IMPOSTAZIONI_URL) else DIRECTORY
                    raise ErroreGoogle(f"Nel progetto Google Cloud va attivata «{nome}».")
                da_ripetere = (
                    stato == 429 or stato >= 500 or _negato_per(risposta, "quota", "ratelimit")
                )
                if not da_ripetere and not (nuovo and stato == 404):
                    return risposta
            attesa = next(attese, None)
            if attesa is None:
                if risposta is not None and risposta.status_code == 404:
                    return risposta
                raise ErroreGoogle(_NON_RISPONDE)
            time.sleep(max(attesa, _attesa_richiesta(risposta)))

    @staticmethod
    def _verifica(risposta: httpx.Response) -> None:
        stato = risposta.status_code
        if stato == 403:
            raise ErroreGoogle(
                "L'account di servizio non può gestire i gruppi: serve il ruolo «Groups Admin». "
                "Se è stato assegnato da poco, possono servire fino a 24 ore."
            )
        if stato >= 400:
            raise ErroreGoogle(f"Google ha rifiutato la richiesta (errore {stato}).")

    @staticmethod
    def _dati(risposta: httpx.Response) -> dict:
        try:
            dati = risposta.json()
        except ValueError:
            dati = None
        if not isinstance(dati, dict):
            raise ErroreGoogle("Google ha dato una risposta che non si legge.") from None
        return dati

    # --- Gruppi ---

    @staticmethod
    def _url(*parti: str) -> str:
        return "/".join([GRUPPI_URL, *(quote(p, safe="") for p in parti)])

    def _pagine(self, url: str, campo: str, **filtri: Any) -> Iterator[dict]:
        params: dict[str, Any] = {"maxResults": 200, **filtri}
        while True:
            risposta = self._chiama("GET", url, params=params)
            self._verifica(risposta)
            dati = self._dati(risposta)
            yield from dati.get(campo, [])
            if not dati.get("nextPageToken"):
                return
            params["pageToken"] = dati["nextPageToken"]

    def gruppi(self) -> list[Gruppo]:
        """Con `domain`, mai con `customer`, che a un account di servizio risponde 404."""
        return [_gruppo(g) for g in self._pagine(GRUPPI_URL, "groups", domain=self.dominio)]

    def cerca(self, chiave: str, *, nuovo: bool = False) -> tuple[Gruppo | None, bool]:
        """Il gruppo con quell'indirizzo o id, e se la risposta è certa. Un 403 può voler dire «non
        esiste» o «è di una persona»: decide l'elenco del dominio, che senza permesso fallisce."""
        risposta = self._chiama("GET", self._url(chiave), nuovo=nuovo)
        if risposta.status_code == 404:
            return None, True
        if risposta.status_code == 403:
            trovati = [g for g in self.gruppi() if chiave in (g.id, g.indirizzo)]
            return (trovati[0], True) if trovati else (None, False)
        self._verifica(risposta)
        return _gruppo(self._dati(risposta)), True

    def crea(self, indirizzo: str, nome: str, descrizione: str) -> Gruppo:
        corpo = {"email": indirizzo, "name": nome, "description": descrizione}
        risposta = self._chiama("POST", GRUPPI_URL, json=corpo)
        if risposta.status_code == 409:
            raise IndirizzoOccupato
        self._verifica(risposta)
        return _gruppo(self._dati(risposta))

    def elimina(self, gruppo_id: str) -> None:
        """Solo per le liste temporanee (D-72). Un gruppo che non c'è più va bene lo stesso."""
        risposta = self._chiama("DELETE", self._url(gruppo_id))
        if risposta.status_code != 404:
            self._verifica(risposta)

    # --- Impostazioni ---

    @staticmethod
    def _url_impostazioni(indirizzo: str) -> str:
        return f"{IMPOSTAZIONI_URL}/{quote(indirizzo, safe='')}"

    def impostazioni(self, indirizzo: str) -> dict[str, str]:
        risposta = self._chiama("GET", self._url_impostazioni(indirizzo), params={"alt": "json"})
        self._verifica(risposta)
        return self._dati(risposta)

    def imposta(self, indirizzo: str, valori: dict[str, str], *, nuovo: bool = False) -> None:
        """Solo i campi indicati: gli altri restano come sono."""
        risposta = self._chiama(
            "PATCH",
            self._url_impostazioni(indirizzo),
            params={"alt": "json"},
            json=valori,
            nuovo=nuovo,
        )
        self._verifica(risposta)

    # --- Membri ---

    def membri(self, gruppo_id: str) -> list[Membro]:
        return [_membro(m) for m in self._pagine(self._url(gruppo_id, "members"), "members")]

    def _esito_membro(self, gruppo_id: str, risposta: httpx.Response) -> Membro:
        stato = risposta.status_code
        if stato == 404 and self.cerca(gruppo_id)[0] is None:
            raise GruppoSparito
        if stato in (400, 404, 412):
            raise IndirizzoRifiutato("Google non accetta l'indirizzo.")
        self._verifica(risposta)
        return _membro(self._dati(risposta))

    def membro(self, gruppo_id: str, chiave: str) -> Membro:
        """Per indirizzo o id: Google riconosce anche le altre grafie di un Gmail."""
        risposta = self._chiama("GET", self._url(gruppo_id, "members", chiave))
        return self._esito_membro(gruppo_id, risposta)

    def aggiungi(
        self, gruppo_id: str, indirizzo: str, ruolo: str, consegna: str, *, nuovo: bool = False
    ) -> Membro:
        corpo = {"email": indirizzo, "role": ruolo, "delivery_settings": consegna}
        risposta = self._chiama("POST", self._url(gruppo_id, "members"), json=corpo, nuovo=nuovo)
        if risposta.status_code == 409:
            raise GiaMembro("È già nel gruppo.")
        return self._esito_membro(gruppo_id, risposta)

    def modifica(self, gruppo_id: str, membro: Membro, ruolo: str, consegna: str) -> Membro:
        corpo = {"email": membro.indirizzo, "role": ruolo, "delivery_settings": consegna}
        url = self._url(gruppo_id, "members", membro.id)
        return self._esito_membro(gruppo_id, self._chiama("PUT", url, json=corpo))

    def togli(self, gruppo_id: str, membro_id: str) -> None:
        risposta = self._chiama("DELETE", self._url(gruppo_id, "members", membro_id))
        if risposta.status_code != 404:
            self._verifica(risposta)

    # --- Verifica del collegamento ---

    def controlla(self) -> list[str]:
        """Che cosa manca, in sola lettura. Vuoto se funziona tutto."""
        problemi: list[str] = []
        gruppi: list[Gruppo] = []
        try:
            gruppi = self.gruppi()
        except ErroreGoogle as errore:
            problemi.append(str(errore))
            if not self._gettone:
                return problemi  # senza token anche il secondo controllo fallirebbe
        # Senza un gruppo da leggere basta che l'API risponda, anche con un rifiuto
        indirizzo = gruppi[0].indirizzo if gruppi else f"verifica-collegamento@{self.dominio}"
        try:
            url = self._url_impostazioni(indirizzo)
            risposta = self._chiama("GET", url, params={"alt": "json"})
            if gruppi:
                self._verifica(risposta)
        except ErroreGoogle as errore:
            if str(errore) not in problemi:
                problemi.append(str(errore))
        return problemi
