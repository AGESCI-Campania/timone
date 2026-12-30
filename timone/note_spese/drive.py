"""Google Drive (D-25): l'unico file che parla con Drive. Solo chiamate HTTP, nessuna regola.

L'account di servizio è membro del solo Drive condiviso delle copie: niente delega di dominio.
Gli identificativi si chiedono a Google prima di creare e si salvano subito: se la risposta si perde,
il tentativo dopo riceve «esiste già» (409) e non nasce un doppione.

I messaggi di `ErroreDrive` li legge la segreteria: mai chiavi, indirizzi o risposte di Google.
"""

import json
import logging
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx
from django.conf import settings
from google.auth.exceptions import GoogleAuthError, TransportError
from google.auth.transport import Request, Response
from google.oauth2 import service_account

for _nome in ("httpx", "httpcore"):  # a livello INFO scrivono gli indirizzi chiamati
    logging.getLogger(_nome).setLevel(logging.WARNING)

# `drive.file` non basta a scrivere in una cartella che l'app non ha creato (il Drive condiviso).
# L'ambito è ampio, ma l'account vede solo i Drive condivisi di cui è membro.
AMBITI = ("https://www.googleapis.com/auth/drive",)
FILE_URL = "https://www.googleapis.com/drive/v3/files"
CARICA_URL = "https://www.googleapis.com/upload/drive/v3/files"
CARTELLA = "application/vnd.google-apps.folder"
TEMPO_MASSIMO = 60

_CREDENZIALI = "Google non accetta le credenziali: controlla la chiave dell'account di servizio."
_NON_RISPONDE = "Google non risponde o ha ricevuto troppe richieste: Timone riproverà da solo."


class ErroreDrive(Exception):
    """Il messaggio è per la segreteria."""


class NonTrovato(ErroreDrive):
    def __init__(self) -> None:
        super().__init__("Un file o una cartella non c'è più su Drive: Timone riproverà da solo.")


def configurato() -> bool:
    return bool(
        (settings.DRIVE_SERVICE_ACCOUNT_JSON or settings.DRIVE_SERVICE_ACCOUNT_FILE)
        and settings.DRIVE_CONDIVISO_ID
    )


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


def _token(http: httpx.Client) -> str:
    testo = settings.DRIVE_SERVICE_ACCOUNT_JSON or Path(
        settings.DRIVE_SERVICE_ACCOUNT_FILE
    ).read_text(encoding="utf-8")
    credenziali = service_account.Credentials.from_service_account_info(
        json.loads(testo), scopes=list(AMBITI)
    )
    credenziali.refresh(_Trasporto(http))
    return credenziali.token or ""


def _motivi(risposta: httpx.Response) -> str:
    """Codici dell'errore, solo per riconoscerlo: mai da mostrare."""
    try:
        errore = risposta.json()["error"]
        return " ".join(str(v.get("reason", "")) for v in errore.get("errors") or []).lower()
    except Exception:
        return ""


class ClientDrive:
    """Uno per giro dello scheduler. Senza nuovi tentativi: li fa la coda, al giro dopo."""

    def __init__(self, trasporto: httpx.BaseTransport | None = None) -> None:
        self._gettone = ""
        self._http = httpx.Client(timeout=TEMPO_MASSIMO, transport=trasporto)

    def _chiama(
        self, metodo: str, url: str, *, ammessi: tuple[int, ...] = (), **kwargs: Any
    ) -> httpx.Response:
        if not self._gettone:
            try:
                self._gettone = _token(self._http)
            except TransportError:
                raise ErroreDrive(_NON_RISPONDE) from None
            except GoogleAuthError, OSError, ValueError, KeyError, TypeError, AttributeError:
                raise ErroreDrive(_CREDENZIALI) from None
        intestazioni = {"Authorization": f"Bearer {self._gettone}", **kwargs.pop("headers", {})}
        try:
            risposta = self._http.request(metodo, url, headers=intestazioni, **kwargs)
        except httpx.HTTPError:
            raise ErroreDrive(_NON_RISPONDE) from None
        stato = risposta.status_code
        if stato < 400 or stato in ammessi:
            return risposta
        if stato == 401:
            self._gettone = ""
            raise ErroreDrive(_CREDENZIALI)
        if stato == 404:
            raise NonTrovato
        motivi = _motivi(risposta)
        if stato == 429 or stato >= 500 or "ratelimit" in motivi:
            raise ErroreDrive(_NON_RISPONDE)
        if "accessnotconfigured" in motivi:
            raise ErroreDrive("Nel progetto Google Cloud va attivata «Google Drive API».")
        if "storagequota" in motivi or "filelimit" in motivi:
            raise ErroreDrive("Il Drive condiviso è pieno.")
        if stato == 403:
            raise ErroreDrive(
                "L'account di servizio non ha il permesso: nel Drive condiviso deve essere Gestore."
            )
        raise ErroreDrive(f"Google ha rifiutato la richiesta (errore {stato}).")

    @staticmethod
    def _json(risposta: httpx.Response) -> dict:
        try:
            dati = risposta.json()
        except ValueError:
            dati = None
        if not isinstance(dati, dict):
            raise ErroreDrive("Google ha dato una risposta che non si legge.") from None
        return dati

    def nuovo_id(self) -> str:
        """Un identificativo da usare per creare: ripetere la creazione non fa doppioni."""
        risposta = self._chiama("GET", f"{FILE_URL}/generateIds", params={"count": 1})
        ids = self._json(risposta).get("ids")
        if not ids:
            raise ErroreDrive("Google ha dato una risposta che non si legge.")
        return ids[0]

    def esiste(self, id_drive: str) -> bool:
        """Falso anche se è nel cestino."""
        risposta = self._chiama(
            "GET",
            f"{FILE_URL}/{quote(id_drive, safe='')}",
            params={"supportsAllDrives": "true", "fields": "id,trashed"},
            ammessi=(404,),
        )
        return risposta.status_code != 404 and not self._json(risposta).get("trashed")

    def crea_cartella(self, id_drive: str, nome: str, dentro: str) -> None:
        self._chiama(
            "POST",
            FILE_URL,
            params={"supportsAllDrives": "true", "fields": "id"},
            json={"id": id_drive, "name": nome, "mimeType": CARTELLA, "parents": [dentro]},
            ammessi=(409,),
        )

    def _carica(self, metodo: str, url: str, dati: dict, contenuto: bytes, tipo: str) -> bool:
        """Caricamento in due passi, senza limite di dimensione. Falso se il file c'è già."""
        risposta = self._chiama(
            metodo,
            url,
            params={"uploadType": "resumable", "supportsAllDrives": "true", "fields": "id"},
            json=dati,
            headers={
                "X-Upload-Content-Type": tipo,
                "X-Upload-Content-Length": str(len(contenuto)),
            },
            ammessi=(409,),
        )
        if risposta.status_code == 409:
            return False
        sessione = risposta.headers.get("Location", "")
        # Il token va solo a Google, qualunque cosa dica la risposta
        if not sessione.startswith("https://www.googleapis.com/"):
            raise ErroreDrive("Google ha dato una risposta che non si legge.")
        risposta = self._chiama(
            "PUT", sessione, content=contenuto, headers={"Content-Type": tipo}, ammessi=(409,)
        )
        return risposta.status_code != 409

    def crea_file(self, id_drive: str, nome: str, dentro: str, contenuto: bytes, tipo: str) -> bool:
        dati = {"id": id_drive, "name": nome, "parents": [dentro], "mimeType": tipo}
        return self._carica("POST", CARICA_URL, dati, contenuto, tipo)

    def aggiorna_file(self, id_drive: str, contenuto: bytes, tipo: str) -> None:
        self._carica("PATCH", f"{CARICA_URL}/{quote(id_drive, safe='')}", {}, contenuto, tipo)

    def elimina(self, id_drive: str) -> None:
        """Per sempre, senza passare dal cestino. Se non c'è più va bene lo stesso."""
        self._chiama(
            "DELETE",
            f"{FILE_URL}/{quote(id_drive, safe='')}",
            params={"supportsAllDrives": "true"},
            ammessi=(404,),
        )
