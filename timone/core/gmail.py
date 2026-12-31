"""Invio con Gmail API: account di servizio con delega a livello di dominio, solo per spedire.

I messaggi di `ErroreGmail` li legge l'amministratore: mai chiavi, indirizzi o risposte di Google.
Documentazione: https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.messages/send
"""

import base64
import email.policy
import hashlib
from collections.abc import Sequence

import httpx
from django.core.mail import EmailMessage
from django.views.decorators.debug import sensitive_variables
from google.auth.exceptions import GoogleAuthError, RefreshError, TransportError
from google.oauth2.service_account import Credentials

from . import google

AMBITO = "https://www.googleapis.com/auth/gmail.send"
URL = "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"
TEMPO_MASSIMO = 15

_NON_RISPONDE = "Google non risponde o ha ricevuto troppe richieste: riprova fra qualche minuto."
_CHIAVE = "Google non accetta la chiave: è sbagliata, revocata o dell'account sbagliato."
_DELEGA = (
    "L'account di servizio non può spedire per questo dominio: controlla la delega a livello di "
    "dominio. Se è stata data da poco, possono servire fino a 24 ore."
)
# Solo in memoria, per processo: un token vale circa un'ora e serve a tutte le email di quel periodo
_accessi: dict[str, Credentials] = {}


class ErroreGmail(Exception):
    """Il messaggio è per l'amministratore."""


@sensitive_variables()
def _accesso(http: httpx.Client, chiave: str, casella: str) -> Credentials:
    voce = hashlib.sha256(f"{casella}|{chiave}".encode()).hexdigest()
    accesso = _accessi.get(voce)
    if accesso is not None and accesso.valid:
        return accesso
    try:
        accesso = google.credenziali(chiave, (AMBITO,), casella)
        accesso.refresh(google.Trasporto(http))
    except TransportError:
        raise ErroreGmail(_NON_RISPONDE) from None
    except RefreshError as errore:
        raise ErroreGmail(_motivo(errore)) from None
    except GoogleAuthError, ValueError, KeyError, TypeError, AttributeError:
        raise ErroreGmail(_CHIAVE) from None
    _accessi.clear()  # una sola configurazione per volta: niente token di quelle vecchie
    _accessi[voce] = accesso
    return accesso


def _motivo(errore: RefreshError) -> str:
    """Dal codice dell'errore, mai dal testo, che ripete gli indirizzi."""
    if errore.retryable:
        return _NON_RISPONDE
    dati = errore.args[1] if len(errore.args) > 1 else None
    codice = dati.get("error") if isinstance(dati, dict) else ""
    if codice in ("unauthorized_client", "access_denied", "admin_policy_enforced"):
        return _DELEGA
    if codice == "invalid_grant":
        return (
            "Google non accetta la casella mittente o la chiave: controlla che la casella esista e "
            "che la chiave non sia stata eliminata."
        )
    return _CHIAVE


def _codici(risposta: httpx.Response) -> str:
    """Codici dell'errore, solo per riconoscerlo: mai da mostrare."""
    try:
        errore = risposta.json()["error"]
        voci = [*(errore.get("errors") or []), *(errore.get("details") or [])]
        return " ".join(str(v.get("reason", "")) for v in voci).lower()
    except Exception:
        return ""


def _grezzo(messaggio: EmailMessage) -> str:
    mime = messaggio.message(policy=email.policy.SMTP)
    if messaggio.bcc:  # Gmail legge i destinatari solo dalle intestazioni
        mime["Bcc"] = ", ".join(messaggio.bcc)
    return base64.urlsafe_b64encode(mime.as_bytes()).decode("ascii")


@sensitive_variables()
def _spedisci(http: httpx.Client, chiave: str, casella: str, messaggio: EmailMessage) -> None:
    corpo = {"raw": _grezzo(messaggio)}
    for tentativo in range(2):
        accesso = _accesso(http, chiave, casella)
        try:
            risposta = http.post(
                URL, json=corpo, headers={"Authorization": f"Bearer {accesso.token}"}
            )
        except httpx.HTTPError:
            raise ErroreGmail(_NON_RISPONDE) from None
        if risposta.status_code == 401 and tentativo == 0:
            _accessi.clear()  # token revocato prima della scadenza
            continue
        break
    stato = risposta.status_code
    if stato < 300:
        return
    codici = _codici(risposta)
    if "accessnotconfigured" in codici or "service_disabled" in codici:
        raise ErroreGmail("Nel progetto Google Cloud va attivata «Gmail API».")
    if stato == 429 or stato >= 500 or "limitexceeded" in codici:
        raise ErroreGmail(_NON_RISPONDE)
    if stato == 401:
        raise ErroreGmail(_CHIAVE)
    if stato == 403:
        raise ErroreGmail(_DELEGA)
    raise ErroreGmail(
        f"Google ha rifiutato il messaggio (errore {stato}): controlla che la casella mittente abbia "
        "Gmail attivo."
    )


@sensitive_variables()
def invia(messaggi: Sequence[EmailMessage], *, chiave: str, casella: str) -> int:
    """Nessun nuovo tentativo dopo un errore: il messaggio potrebbe essere già partito."""
    spediti = 0
    with httpx.Client(timeout=TEMPO_MASSIMO) as http:
        for messaggio in messaggi:
            if messaggio.recipients():
                _spedisci(http, chiave, casella, messaggio)
                spediti += 1
    return spediti
