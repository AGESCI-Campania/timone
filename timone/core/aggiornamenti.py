"""Aggiornamento del server dal web (D-75), solo per l'amministratore. Modello: Tana.

Django scrive SOLO `richiesta.json` in `settings.AGGIORNAMENTI_DIR` (bind mount di
/opt/timone/aggiornamenti); sull'host la unit `timone-aggiorna.path` la vede e lancia
`scripts/esegui-aggiornamento.sh`, che esegue `scripts/aggiorna.sh` e lascia l'esito in
`stato.json`. Il container non ha mai accesso a Docker. Finché l'amministratore del server non ha
installato la unit (file `installato`) la pagina è di sola lettura.
"""

import contextlib
import datetime
import json
import logging
import os
import re
import tempfile
import time
import tomllib
from functools import cache
from pathlib import Path
from typing import Any

import httpx
from allauth.account import app_settings as allauth_settings
from allauth.account.internal.flows.login import get_authentication_records
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import HttpRequest
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from timone.accounts.adapters import lettura_gruppi

from .models import ReleaseGitHub, RichiestaAggiornamento
from .storico import registra

log = logging.getLogger("timone.aggiornamenti")

URL_ULTIMA_RELEASE = "https://api.github.com/repos/AGESCI-Campania/timone/releases/latest"
FILE_RICHIESTA = "richiesta.json"
FILE_IN_CORSO = "in-corso.json"
FILE_STATO = "stato.json"
FILE_INSTALLATO = "installato"
MAX_RIGHE_LOG = 200
CONTROLLO_OGNI = datetime.timedelta(hours=24)
_TAG = re.compile(r"v?(\d+)\.(\d+)\.(\d+)")
Stato = RichiestaAggiornamento.Stato
APERTI = (Stato.IN_ATTESA, Stato.IN_CORSO)
ESITI = {"completato": Stato.COMPLETATO, "fallito": Stato.FALLITO}


@cache
@cache
def versione_in_uso() -> str:
    """Come `versione_installata`, letta una volta sola: serve in ogni pagina."""
    return versione_installata()


def versione_installata() -> str:
    """X.Y.Z di pyproject.toml: cambia solo con una nuova immagine."""
    try:
        with open(settings.BASE_DIR / "pyproject.toml", "rb") as f:
            return str(tomllib.load(f)["project"]["version"])
    except OSError, tomllib.TOMLDecodeError, KeyError:
        return "?"


def _numeri(versione: str) -> tuple[int, ...] | None:
    trovata = _TAG.fullmatch(versione or "")
    return tuple(int(n) for n in trovata.groups()) if trovata else None


def e_successiva(tag: str, installata: str) -> bool:
    nuova, attuale = _numeri(tag), _numeri(installata)
    return bool(tag.startswith("v") and nuova and (attuale is None or nuova > attuale))


def disponibile() -> bool:
    return e_successiva(ReleaseGitHub.corrente().versione, versione_installata())


def controlla_release() -> ReleaseGitHub:
    """Legge l'ultima release da GitHub (repo pubblico, senza token). Non solleva: l'errore si
    salva e si mostra nella pagina."""
    release = ReleaseGitHub.corrente()
    try:
        risposta = httpx.get(
            URL_ULTIMA_RELEASE,
            headers={"Accept": "application/vnd.github+json", "User-Agent": "timone"},
            timeout=10,
        )
        risposta.raise_for_status()
        dati = risposta.json()
        release.versione = str(dati.get("tag_name") or "")[:40]
        release.note = str(dati.get("body") or "")
        release.pubblicata_il = parse_datetime(dati.get("published_at") or "")
        url = str(dati.get("html_url") or "")
        release.url = url[:500] if url.startswith("https://github.com/") else ""
        release.errore = ""
    except httpx.HTTPStatusError as errore:
        release.errore = (
            "Nessuna release pubblicata."
            if errore.response.status_code == 404
            else f"GitHub ha risposto con l'errore {errore.response.status_code}."
        )
    except (httpx.HTTPError, ValueError) as errore:
        log.warning("Controllo dell'ultima release non riuscito: %s", type(errore).__name__)
        release.errore = "GitHub non è raggiungibile."
    release.controllata_il = timezone.now()
    release.save()
    return release


def controllo_periodico() -> None:
    """Dallo scheduler: al massimo una volta al giorno."""
    if not settings.AGGIORNAMENTI_CONTROLLO_RELEASE:
        return
    controllata = ReleaseGitHub.corrente().controllata_il
    if controllata is None or timezone.now() - controllata > CONTROLLO_OGNI:
        controlla_release()


# --- File di scambio con l'host -----------------------------------------------------------


def _file(nome: str) -> Path:
    return Path(settings.AGGIORNAMENTI_DIR) / nome


def installato() -> bool:
    """La unit systemd è stata installata dall'amministratore del server."""
    return _file(FILE_INSTALLATO).exists()


def _scrivi_json(percorso: Path, dati: dict[str, Any]) -> None:
    """File temporaneo nella stessa cartella, poi rename: l'host non lo vede mai a metà."""
    fd, provvisorio = tempfile.mkstemp(dir=percorso.parent, prefix=".richiesta-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(dati, f)
        os.chmod(provvisorio, 0o640)
        os.replace(provvisorio, percorso)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(provvisorio)
        raise


def _leggi_stato() -> dict[str, Any]:
    try:
        dati = json.loads(_file(FILE_STATO).read_text(encoding="utf-8"))
    except OSError, ValueError:
        return {}
    return dati if isinstance(dati, dict) else {}


def autenticazione_recente(request: HttpRequest) -> bool:
    """Identità confermata negli ultimi 5 minuti (limite di allauth). Mai durante
    un'impersonificazione. Con un ruolo globale vale solo un passaggio da Sestante, che rilegge i
    gruppi (D-82); il superutente di emergenza rifà il suo accesso."""
    if getattr(request.user, "utente_reale", None):
        return False
    adesso = time.time()
    if not request.user.is_superuser:  # type: ignore[union-attr]
        lettura = lettura_gruppi(request, request.user)
        return lettura is not None and adesso - lettura < allauth_settings.REAUTHENTICATION_TIMEOUT
    return any(
        adesso - float(prova.get("at") or 0) < allauth_settings.REAUTHENTICATION_TIMEOUT
        for prova in get_authentication_records(request, request.user)  # type: ignore[arg-type]
    )


def richiesta_aperta() -> RichiestaAggiornamento | None:
    return RichiestaAggiornamento.objects.filter(stato__in=APERTI).first()


@transaction.atomic
def richiedi(utente: Any, versione: str) -> RichiestaAggiornamento:
    """Solo l'ultima release nota, successiva all'installata, senza altri aggiornamenti aperti."""
    if not installato():
        raise ValidationError("L'aggiornamento dal web non è installato sul server.")
    release = ReleaseGitHub.objects.select_for_update().filter(pk=1).first()
    if release is None or not versione or release.versione != versione:
        raise ValidationError("La versione richiesta non è l'ultima disponibile.")
    if not e_successiva(versione, versione_installata()):
        raise ValidationError(f"La {versione} non è successiva a quella installata.")
    if richiesta_aperta() or _file(FILE_IN_CORSO).exists() or _file(FILE_RICHIESTA).exists():
        raise ValidationError("C'è già un aggiornamento in attesa o in corso.")
    richiesta = RichiestaAggiornamento.objects.create(
        versione=versione,
        versione_partenza=versione_installata(),
        richiesta_da=utente,
        messaggio="In attesa che il server la prenda in carico.",
    )
    registra("aggiornamento.richiesto", richiesta, utente=utente, versione=versione)
    try:
        _scrivi_json(_file(FILE_RICHIESTA), {"id": richiesta.pk, "versione": versione})
    except OSError as errore:
        log.error("Richiesta di aggiornamento non scritta: %s", errore.strerror)
        raise ValidationError("La cartella degli aggiornamenti non è scrivibile.") from None
    return richiesta


@transaction.atomic
def annulla(utente: Any) -> None:
    richiesta = richiesta_aperta()
    if richiesta is None:
        raise ValidationError("Nessun aggiornamento da annullare.")
    try:
        # Se il server l'ha già presa in carico il file non c'è più
        _file(FILE_RICHIESTA).unlink()
    except OSError:
        raise ValidationError("Il server ha già iniziato: non si può più annullare.") from None
    richiesta.stato = Stato.ANNULLATO
    richiesta.messaggio = "Annullato prima dell'avvio."
    richiesta.completato_il = timezone.now()
    richiesta.save()
    registra("aggiornamento.annullato", richiesta, utente=utente)


def allinea() -> RichiestaAggiornamento | None:
    """Riporta nel database l'avanzamento scritto dal server; l'ultima richiesta, se c'è."""
    ultima = RichiestaAggiornamento.objects.first()
    if ultima is None or not ultima.aperta:
        return ultima
    stato = _leggi_stato()
    if stato.get("id") != ultima.pk:
        if ultima.stato == Stato.IN_ATTESA and _file(FILE_IN_CORSO).exists():
            ultima.stato = Stato.IN_CORSO
            ultima.messaggio = "Presa in carico dal server."
            ultima.save()
        return ultima
    ultima.messaggio = str(stato.get("messaggio") or "")[:500]
    percentuale = stato.get("percentuale")
    if isinstance(percentuale, int):
        ultima.percentuale = max(0, min(100, percentuale))
    if isinstance(righe := stato.get("log"), list):
        ultima.log = "\n".join(str(r) for r in righe[-MAX_RIGHE_LOG:])
    ultima.stato = ESITI.get(str(stato.get("esito")), Stato.IN_CORSO)
    if not ultima.aperta:
        ultima.completato_il = timezone.now()
    ultima.save()
    return ultima
