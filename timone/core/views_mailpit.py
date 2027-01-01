"""L'interfaccia di Mailpit dentro Timone (Impostazioni → Email), solo per amministratori.

Passa soltanto ciò che è nell'elenco `_ROTTE`, verso un indirizzo fisso. Il contenuto delle email è
ostile per definizione: questa pagina sta sullo stesso sito di Timone, quindi nessuno script può
arrivare da un messaggio (CSP per tipo di risposta) e quelli di Mailpit parlano solo con questa pagina.
"""

import json
import logging
import re
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

import httpx
from django.conf import settings
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseNotAllowed
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.csp import CSP, build_policy
from django.views.decorators.csrf import csrf_exempt

from timone.accounts.permessi import e_amministratore, richiede

from . import configurazione

log = logging.getLogger("timone.mailpit")

ATTESA = httpx.Timeout(10, connect=5)
ATTESA_TOTALE = 30  # secondi
RISPOSTA_MASSIMA = 25 * 1024 * 1024
RICHIESTA_MASSIMA = 256 * 1024
IMMAGINI = ("image/png", "image/jpeg", "image/gif", "image/webp")
_STATICI = {
    "js": "text/javascript; charset=utf-8",
    "css": "text/css; charset=utf-8",
    "svg": "image/svg+xml",
    "png": "image/png",
    "woff": "font/woff",
    "woff2": "font/woff2",
}

# --- Che cosa passa -------------------------------------------------------------------------


@dataclass(frozen=True)
class Rotta:
    percorso: re.Pattern[str]
    tipo: str
    metodi: tuple[str, ...] = ("GET",)
    parametri: tuple[str, ...] = ()


def _rotta(percorso: str, tipo: str, *metodi: str, parametri: tuple[str, ...] = ()) -> Rotta:
    return Rotta(re.compile(percorso, re.ASCII), tipo, metodi or ("GET",), parametri)


_ID = r"[A-Za-z0-9_-]{1,64}"
_MESSAGGIO = rf"api/v1/message/{_ID}"
_ELENCO = ("start", "limit", "query", "tz", "before")
# Restano fuori apposta: l'inoltro a un destinatario vero («release»), l'invio («send»), e ciò che fa
# partire richieste dal server verso gli indirizzi scritti nelle email («link-check» e «proxy»)
_ROTTE = (
    _rotta(rf"(search|view/{_ID})?", "app"),
    _rotta(r"dist/[A-Za-z0-9_-]+\.(js|css|woff2?)", "statico"),
    _rotta(r"(favicon|mailpit)\.svg|notification\.png", "statico"),
    _rotta(rf"view/{_ID}\.html", "html"),
    _rotta(rf"view/{_ID}\.txt", "testo"),
    _rotta(r"api/v1/(info|webui|tags)", "json"),
    _rotta(r"api/v1/(messages|search)", "json", parametri=_ELENCO),
    _rotta(rf"{_MESSAGGIO}(/headers|/html-check)?", "json"),
    _rotta(rf"{_MESSAGGIO}/raw", "testo", parametri=("dl",)),
    _rotta(rf"{_MESSAGGIO}/part/[0-9]+(\.[0-9]+)*(/thumb)?", "allegato"),
    _rotta(r"api/v1/messages", "esito", "PUT", "DELETE"),
    _rotta(r"api/v1/search", "esito", "DELETE", parametri=("query", "tz")),
    _rotta(r"api/v1/tags", "esito", "PUT"),
    _rotta(r"api/v1/tags/(?!\.+\Z)[\w .@-]{1,100}", "esito", "PUT", "DELETE"),
)


def _trova(request: HttpRequest, percorso: str) -> Rotta | HttpResponse:
    possibili = [r for r in _ROTTE if r.percorso.fullmatch(percorso)]
    if not possibili:
        raise Http404
    for rotta in possibili:
        if request.method in rotta.metodi:
            return rotta
    return HttpResponseNotAllowed(sorted({m for r in possibili for m in r.metodi}))


def _dalla_stessa_origine(request: HttpRequest) -> bool:
    """Gli script di Mailpit non conoscono il token di Django. I browser mandano sempre Origin con
    PUT e DELETE: senza, o se vale «null» (il contenuto di una email), non si modifica niente."""
    return request.headers.get("Origin") == f"{request.scheme}://{request.get_host()}" and (
        request.headers.get("Sec-Fetch-Site", "same-origin") == "same-origin"
    )


def _corpo(request: HttpRequest) -> bytes:
    """Solo un oggetto JSON, riscritto da qui."""
    try:
        if int(request.headers.get("Content-Length") or 0) > RICHIESTA_MASSIMA:
            raise PermissionDenied
        dati = json.loads(request.body or b"{}")
    except ValueError, RecursionError:
        raise PermissionDenied from None
    if not isinstance(dati, dict):
        raise PermissionDenied
    return json.dumps(dati).encode()


# --- Il collegamento con Mailpit ------------------------------------------------------------


class MailpitNonRisponde(Exception):
    pass


def _chiedi(
    metodo: str, percorso: str, parametri: Mapping[str, str], corpo: bytes | None
) -> tuple[int, str, bytes]:
    """Indirizzo fisso, nessuna intestazione del browser inoltrata, nessun rimando seguito."""
    indirizzo = f"{settings.MAILPIT_WEB}{reverse('core:mailpit')}{quote(percorso, safe='/')}"
    intestazioni = {"Accept-Encoding": "identity"}
    if corpo is not None:
        intestazioni["Content-Type"] = "application/json"
    scadenza = time.monotonic() + ATTESA_TOTALE
    try:
        with (
            httpx.Client(timeout=ATTESA, trust_env=False, follow_redirects=False) as http,
            http.stream(
                metodo, indirizzo, params=parametri, headers=intestazioni, content=corpo
            ) as risposta,
        ):
            contenuto = bytearray()
            for pezzo in risposta.iter_bytes():
                contenuto += pezzo
                if len(contenuto) > RISPOSTA_MASSIMA or time.monotonic() > scadenza:
                    raise MailpitNonRisponde("risposta troppo grande o troppo lenta")
            tipo = risposta.headers.get("Content-Type", "").split(";")[0].strip().lower()
            return risposta.status_code, tipo, bytes(contenuto)
    except (httpx.HTTPError, httpx.StreamError) as errore:
        raise MailpitNonRisponde(type(errore).__name__) from None


# --- La risposta ----------------------------------------------------------------------------


def _csp(request: HttpRequest, tipo: str) -> dict[str, Any]:
    """La deroga alla CSP di Timone: vale solo per le risposte di questa pagina."""
    chiusa: dict[str, Any] = {
        "default-src": [CSP.NONE],
        "base-uri": [CSP.NONE],
        "form-action": [CSP.NONE],
        "frame-ancestors": [CSP.NONE],
    }
    radice = request.build_absolute_uri(reverse("core:mailpit"))
    immagini = [radice, request.build_absolute_uri(settings.STATIC_URL), "data:"]
    if tipo == "app":
        # Gli script solo da dist/: gli allegati stanno sotto api/ e non possono mai diventarlo. Le
        # richieste solo verso Mailpit, mai verso il resto di Timone. Lo stile inline serve alle
        # email, che Mailpit mostra in un riquadro che eredita questa CSP.
        return {
            **chiusa,
            "script-src": [f"{radice}dist/"],
            "style-src": [f"{radice}dist/", CSP.UNSAFE_INLINE],
            "img-src": [*immagini, "blob:"],
            "font-src": [f"{radice}dist/", "data:"],
            "connect-src": [radice],
            "frame-src": [radice],
        }
    if tipo == "html":  # l'email da sola: origine separata da Timone e nessuno script
        return {
            **chiusa,
            "style-src": [CSP.UNSAFE_INLINE],
            "img-src": immagini,
            "sandbox": ["allow-popups", "allow-popups-to-escape-sandbox"],
        }
    if tipo == "testo":  # Mailpit mostra il sorgente in un riquadro e ne legge l'altezza
        return {**chiusa, "frame-ancestors": [CSP.SELF], "sandbox": ["allow-same-origin"]}
    return {**chiusa, "sandbox": True}


def _tipo_di_contenuto(tipo: str, percorso: str, ricevuto: str) -> str:
    """Lo decide la rotta, non chi ha scritto l'email."""
    if tipo == "statico":
        return _STATICI[percorso.rsplit(".", 1)[1]]
    if tipo == "allegato":
        return ricevuto if ricevuto in IMMAGINI else "application/octet-stream"
    return {
        "app": "text/html; charset=utf-8",
        "html": "text/html; charset=utf-8",
        "json": "application/json",
    }.get(tipo, "text/plain; charset=utf-8")


def _risposta(
    request: HttpRequest, tipo: str, contenuto: bytes, *, stato: int = 200, contenuto_di: str
) -> HttpResponse:
    risposta = HttpResponse(contenuto, status=stato, content_type=contenuto_di)
    risposta["Content-Security-Policy"] = build_policy(_csp(request, tipo))
    risposta["X-Frame-Options"] = "SAMEORIGIN" if tipo == "testo" else "DENY"
    risposta["X-Content-Type-Options"] = "nosniff"
    risposta["Referrer-Policy"] = "no-referrer"
    risposta["Cross-Origin-Resource-Policy"] = "same-origin"
    risposta["Cache-Control"] = (
        "private, max-age=3600" if tipo == "statico" and stato == 200 else "private, no-store"
    )
    return risposta


def _solo_di_persona(view: Callable[..., HttpResponse]) -> Callable[..., Any]:
    """Nemmeno in lettura al posto di un altro: nelle email ci sono inviti e link di conferma."""

    def controllata(request: HttpRequest, percorso: str = "") -> HttpResponse:
        if getattr(request.user, "utente_reale", None):
            raise PermissionDenied
        return view(request, percorso)

    return richiede(e_amministratore)(controllata)


@csrf_exempt  # al suo posto `_dalla_stessa_origine`
@_solo_di_persona
def mailpit(request: HttpRequest, percorso: str = "") -> HttpResponse:
    if not configurazione.mailpit_attivo():
        raise Http404
    rotta = _trova(request, percorso)
    if isinstance(rotta, HttpResponse):
        return rotta
    corpo = None
    if request.method != "GET":
        if not _dalla_stessa_origine(request):
            raise PermissionDenied
        corpo = _corpo(request)
    parametri = {nome: request.GET[nome] for nome in rotta.parametri if nome in request.GET}
    try:
        stato, ricevuto, contenuto = _chiedi(str(request.method), percorso, parametri, corpo)
        if 300 <= stato < 400 or stato >= 500:
            raise MailpitNonRisponde(f"stato {stato}")
    except MailpitNonRisponde as errore:
        log.warning("Mailpit non risponde: %s", errore)
        if rotta.tipo == "app":
            messages.error(
                request, "Mailpit non risponde: controlla che il servizio sia acceso sul server."
            )
            return redirect("core:email")
        testo = "text/plain; charset=utf-8"
        return _risposta(request, "esito", b"Mailpit non risponde.", stato=502, contenuto_di=testo)
    if stato >= 400:
        testo = "text/plain; charset=utf-8"
        return _risposta(request, "esito", contenuto, stato=stato, contenuto_di=testo)
    risposta = _risposta(
        request,
        rotta.tipo,
        contenuto,
        contenuto_di=_tipo_di_contenuto(rotta.tipo, percorso, ricevuto),
    )
    if rotta.tipo == "allegato" and ricevuto not in IMMAGINI:
        risposta["Content-Disposition"] = "attachment"
    elif "dl" in parametri:
        risposta["Content-Disposition"] = 'attachment; filename="messaggio.eml"'
    return risposta
