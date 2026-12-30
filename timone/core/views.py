from django.db import connection
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render

from .errori import pagina_statica


def home(request: HttpRequest) -> HttpResponse:
    return render(request, "core/home.html")


def healthz(request: HttpRequest) -> HttpResponse:
    """200 se l'app risponde e il database esegue una query. Nessuna autenticazione, nessun dato."""
    with connection.cursor() as cursore:
        cursore.execute("SELECT 1")
    return HttpResponse("ok", content_type="text/plain")


# --- PWA (D-15): installabile, solo online -----------------------------------------------


def manifest(request: HttpRequest) -> HttpResponse:
    return render(request, "pwa/manifest.webmanifest", content_type="application/manifest+json")


def service_worker(request: HttpRequest) -> HttpResponse:
    """Alla radice, così vale per tutto il sito. Senza rete mostra solo la pagina di avviso."""
    risposta = render(request, "pwa/sw.js", content_type="text/javascript")
    risposta["Cache-Control"] = "no-cache"
    return risposta


def senza_rete(request: HttpRequest) -> HttpResponse:
    return pagina_statica(request, "pwa/senza_rete.html")
