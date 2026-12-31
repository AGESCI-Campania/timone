from django.db import connection
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import render
from django.templatetags.static import static
from django.views.decorators.http import require_safe

from . import cose_da_fare
from .errori import pagina_statica


@require_safe
def home(request: HttpRequest) -> HttpResponse:
    cose = cose_da_fare.per(request.user) if request.user.is_authenticated else []
    return render(request, "core/home.html", {"cose_da_fare": cose})


@require_safe
def healthz(request: HttpRequest) -> HttpResponse:
    """200 se l'app risponde e il database esegue una query. Nessuna autenticazione, nessun dato."""
    with connection.cursor() as cursore:
        cursore.execute("SELECT 1")
    return HttpResponse("ok", content_type="text/plain")


# --- PWA (D-15): installabile, solo online -----------------------------------------------


@require_safe
def favicon(request: HttpRequest) -> HttpResponse:
    """I browser la cercano qui nelle pagine senza <link>: admin e pagine d'errore."""
    return HttpResponseRedirect(static("timone/img/pwa/favicon.ico"))


@require_safe
def manifest(request: HttpRequest) -> HttpResponse:
    return render(request, "pwa/manifest.webmanifest", content_type="application/manifest+json")


@require_safe
def service_worker(request: HttpRequest) -> HttpResponse:
    """Alla radice, così vale per tutto il sito. Senza rete mostra solo la pagina di avviso."""
    risposta = render(request, "pwa/sw.js", content_type="text/javascript")
    risposta["Cache-Control"] = "no-cache"
    return risposta


@require_safe
def senza_rete(request: HttpRequest) -> HttpResponse:
    return pagina_statica(request, "pwa/senza_rete.html")
