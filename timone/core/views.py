from django.db import connection
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import render
from django.templatetags.static import static
from django.views.decorators.http import require_safe

from timone.accounts.permessi import e_amministratore, e_segreteria, ruoli_da_proteggere

from . import configurazione, cose_da_fare, da_sapere
from .errori import pagina_statica
from .menu import icona_della_pagina


@require_safe
def home(request: HttpRequest) -> HttpResponse:
    utente = request.user
    if not utente.is_authenticated:
        return render(request, "core/home.html")
    cose = list(cose_da_fare.per(utente))
    contesto = {
        "cose_da_fare": [(c, icona_della_pagina(c.url)) for c in cose],
        "urgenti": sum(c.urgente for c in cose),
        # Un account senza capo è normale per chi ha un ruolo: l'invito è solo per gli altri
        "invito_codice_socio": not (
            utente.capo_id or utente.is_superuser or ruoli_da_proteggere(utente)
        ),
        "avviso_mailpit": e_segreteria(utente) and configurazione.mailpit_attivo(),
        "da_sapere": da_sapere.per(utente),
        "suggerisci_app": not utente.suggerimento_app_nascosto
        and not getattr(utente, "utente_reale", None),
        "puo_leggere_mailpit": e_amministratore(utente)
        and not getattr(utente, "utente_reale", None),
    }
    return render(request, "core/home.html", contesto)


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
