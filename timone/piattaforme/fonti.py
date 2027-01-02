"""Ultime versioni pubblicate: GitHub, PyPI, linee guida, endoflife.date.

Solo indirizzi fissi e pubblici, senza token e senza dati di Timone. Ogni fonte fallisce da sola:
resta il valore di prima, che dopo una settimana non vale più.
"""

import datetime
import logging
import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from typing import Any

import httpx
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime

from .confronto import chiave, piu_recente, stabile
from .elenco import APPLICATIVI, PIATTAFORME, Piattaforma
from .models import Controllo

log = logging.getLogger("timone.piattaforme")

ORGANIZZAZIONE = "AGESCI-Campania"
LINEE_GUIDA = (
    f"https://raw.githubusercontent.com/{ORGANIZZAZIONE}/agesci-campania-linee-guida/main/docs"
)
OGNI = datetime.timedelta(hours=24)
# A richiesta: GitHub accetta 60 letture all'ora senza token, e ogni controllo ne fa sei
A_RICHIESTA_OGNI = datetime.timedelta(minutes=10)
VALE = datetime.timedelta(days=7)
MASSIMO = 8 * 1024 * 1024
_COMMIT = re.compile(r"[0-9a-f]{40}")
_LINEE_GUIDA = re.compile(r"\*\*Versione (\d+\.\d+)\*\*")
_RIGA_REGISTRO = re.compile(r"^\|[^|]*\|\s*`([^`|]+)`\s*\|[^|]*\|[^|]*\|\s*(v\d+\.\d+)\s*\|", re.M)


class FonteNonValida(Exception):
    """La risposta è arrivata ma non ha la forma attesa."""


def _leggi(url: str) -> httpx.Response:
    with httpx.stream("GET", url, headers={"User-Agent": "timone"}, timeout=10) as risposta:
        risposta.raise_for_status()
        corpo = bytearray()
        for pezzo in risposta.iter_bytes():
            corpo += pezzo
            if len(corpo) > MASSIMO:
                raise FonteNonValida
        return httpx.Response(200, content=bytes(corpo))


def _oggetto(dati: Any) -> dict[str, Any]:
    if not isinstance(dati, dict):
        raise FonteNonValida
    return dati


def _release(repo: str) -> dict[str, str]:
    dati = _oggetto(
        _leggi(f"https://api.github.com/repos/{ORGANIZZAZIONE}/{repo}/releases/latest").json()
    )
    versione = str(dati.get("tag_name") or "")
    if not stabile(versione):
        raise FonteNonValida
    return {
        "versione": versione,
        "del": str(dati.get("published_at") or ""),
        "url": f"https://github.com/{ORGANIZZAZIONE}/{repo}/releases/tag/{versione}",
    }


def _ultimo_tag(repo: str) -> dict[str, str]:
    """Per chi mette i tag ma non sempre pubblica la release su GitHub."""
    elenco = _leggi(
        f"https://api.github.com/repos/{ORGANIZZAZIONE}/{repo}/tags?per_page=100"
    ).json()
    if not isinstance(elenco, list):
        raise FonteNonValida
    tag = {str(t.get("name")): _oggetto(t.get("commit")).get("sha") for t in map(_oggetto, elenco)}
    versioni = [v for v in tag if v.startswith("v") and stabile(v)]
    if not versioni:
        raise FonteNonValida
    ultima = max(versioni, key=lambda v: chiave(v) or ((), 0, 0))
    return {
        "versione": ultima,
        "del": _commit(repo, str(tag[ultima]))["del"],
        "url": f"https://github.com/{ORGANIZZAZIONE}/{repo}/releases/tag/{ultima}",
    }


def _commit(repo: str, quale: str = "main") -> dict[str, str]:
    dati = _oggetto(
        _leggi(f"https://api.github.com/repos/{ORGANIZZAZIONE}/{repo}/commits/{quale}").json()
    )
    sha = str(dati.get("sha") or "")
    quando = str(_oggetto(_oggetto(dati.get("commit")).get("committer")).get("date") or "")
    if not _COMMIT.fullmatch(sha) or parse_datetime(quando) is None:
        raise FonteNonValida
    return {"commit": sha, "del": quando}


def _tema() -> dict[str, str]:
    dati = _oggetto(_leggi("https://pypi.org/pypi/django-agesci-campania-theme/json").json())
    # Anche le preliminari: il tema 3 è ancora in alpha. Una versione ritirata non conta
    versioni = [
        v
        for v, file in _oggetto(dati.get("releases")).items()
        if chiave(v) and file and not all(f.get("yanked") for f in file)
    ]
    if not versioni:
        raise FonteNonValida
    ultima = max(versioni, key=lambda v: chiave(v) or ((), 0, 0))
    return {
        "versione": ultima,
        "url": f"https://pypi.org/project/django-agesci-campania-theme/{ultima}/",
    }


def _linee_guida() -> dict[str, Any]:
    trovata = _LINEE_GUIDA.search(_leggi(f"{LINEE_GUIDA}/LINEE-GUIDA.md").text)
    dichiarate = dict(_RIGA_REGISTRO.findall(_leggi(f"{LINEE_GUIDA}/REGISTRO.md").text))
    if not trovata or not dichiarate:
        raise FonteNonValida
    return {"versione": f"v{trovata[1]}", "dichiarate": dichiarate}


def _serie(prodotto: str) -> list[dict[str, str]]:
    elenco = _leggi(f"https://endoflife.date/api/{prodotto}.json").json()
    if not isinstance(elenco, list):
        raise FonteNonValida
    serie = []
    for riga in elenco:
        dati = _oggetto(riga)
        nome, ultima, fine = str(dati.get("cycle")), str(dati.get("latest")), dati.get("eol")
        if not stabile(nome) or not stabile(ultima):
            continue
        if prodotto == "nginx" and int(nome.split(".")[-1]) % 2:
            continue  # numeri dispari: il ramo di sviluppo di nginx
        # `eol` è una data, oppure vero (già finita) o falso (data non nota)
        fine = fine if isinstance(fine, str) and parse_date(fine) else ("finita" if fine else "")
        serie.append({"serie": nome, "ultima": ultima, "fine": fine})
    if not serie:
        raise FonteNonValida
    return serie


def _pubblicata(piattaforma: Piattaforma) -> Callable[[], Any]:
    if piattaforma.segue == "pacchetto":
        return _tema
    leggi = {"release": _release, "tag": _ultimo_tag, "commit": _commit}[piattaforma.segue]
    return partial(leggi, piattaforma.repo)


def _fonti() -> dict[str, tuple[str, Callable[[], Any]]]:
    """{codice: (nome mostrato negli errori, funzione)}"""
    fonti = {p.codice: (p.nome, _pubblicata(p)) for p in PIATTAFORME}
    fonti["linee-guida"] = ("Linee guida", _linee_guida)
    for codice, nome in APPLICATIVI.items():
        fonti[codice] = (nome, partial(_serie, codice))
    return fonti


def controlla() -> Controllo:
    """Rilegge tutte le fonti. Non solleva: gli errori si mostrano nella pagina."""
    adesso = timezone.now()
    nuove, errori = {}, []
    fonti = _fonti()
    # Insieme, perché una pagina web aspetta la risposta. Le fonti non usano il database
    with ThreadPoolExecutor(max_workers=len(fonti)) as gruppo:
        letture = {codice: gruppo.submit(leggi) for codice, (_, leggi) in fonti.items()}
    for codice, (nome, _) in fonti.items():
        try:
            nuove[codice] = {"dati": letture[codice].result(), "letta_il": adesso.isoformat()}
        except (httpx.HTTPError, FonteNonValida, ValueError, AttributeError, TypeError) as errore:
            log.warning("Versione di %s non letta: %s", codice, type(errore).__name__)
            errori.append(nome)
    with transaction.atomic():
        Controllo.objects.get_or_create(pk=1)
        riga = Controllo.objects.select_for_update().get(pk=1)
        riga.fonti = {**riga.fonti, **nuove}
        riga.errori = errori
        riga.controllato_il = adesso
        riga.save(update_fields=["fonti", "errori", "controllato_il"])
    return riga


def controllo_periodico() -> None:
    """Dallo scheduler: al massimo una volta al giorno."""
    if not settings.AGGIORNAMENTI_CONTROLLO_RELEASE:
        return
    controllato = Controllo.corrente().controllato_il
    if controllato is None or timezone.now() - controllato > OGNI:
        controlla()


def controlla_a_richiesta() -> bool:
    """Falso se l'ultimo controllo è troppo recente per rifarlo."""
    controllato = Controllo.corrente().controllato_il
    if controllato is not None and timezone.now() - controllato < A_RICHIESTA_OGNI:
        return False
    controlla()
    return True


def dati(riga: Controllo, codice: str) -> Any:
    """Il contenuto di una fonte, None se manca o è troppo vecchio per fidarsene."""
    fonte = riga.fonti.get(codice) or {}
    letta = parse_datetime(fonte.get("letta_il") or "")
    if letta is None or timezone.now() - letta > VALE:
        return None
    return fonte.get("dati")


def serie_di(elenco: list[dict[str, str]], versione: str) -> dict[str, str] | None:
    """La serie a cui appartiene una versione: 2.11.9 sta nella «2», 8.8.4 nella «8.8»."""
    adatte = [s for s in elenco if f"{versione}.".startswith(f"{s['serie']}.")]
    return max(adatte, key=lambda s: len(s["serie"]), default=None)


def serie_piu_recente(elenco: list[dict[str, str]], di: str) -> dict[str, str] | None:
    nuove = [s for s in elenco if piu_recente(s["serie"], di)]
    return max(nuove, key=lambda s: chiave(s["serie"]) or ((), 0, 0), default=None)
