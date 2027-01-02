"""Pagine d'errore statiche: funzionano anche con il database fermo.

I template si leggono senza richiesta, così non girano i context processor. Hanno il CSS inline
(sono autonome), quindi portano una CSP propria che ammette solo quello.
"""

from contextlib import suppress
from typing import Any

from django.http import HttpRequest, HttpResponse
from django.template.loader import render_to_string
from django.utils.csp import CSP
from django.views.decorators.csp import csp_override

CSP_PAGINA_STATICA = {
    "default-src": [CSP.NONE],
    "style-src": [CSP.UNSAFE_INLINE],
    "base-uri": [CSP.NONE],
    "form-action": [CSP.NONE],
    "frame-ancestors": [CSP.NONE],
}


@csp_override(CSP_PAGINA_STATICA)
def pagina_statica(
    request: HttpRequest, template: str, stato: int = 200, **contesto: Any
) -> HttpResponse:
    return HttpResponse(render_to_string(template, contesto), status=stato)


@csp_override(CSP_PAGINA_STATICA | {"script-src": [CSP.SELF]})
def pagina_manutenzione(request: HttpRequest, messaggio: str) -> HttpResponse:
    """L'unica pagina statica con uno script: riprova da sola (static/timone/js/riprova.js)."""
    corpo = render_to_string("core/manutenzione.html", {"messaggio": messaggio})
    return HttpResponse(corpo, status=503)


def _conferma(request: HttpRequest) -> dict[str, Any]:
    """Legge sessione e ruoli: se il database è fermo la pagina d'errore esce lo stesso."""
    from .impostazioni import conferma_ruoli

    with suppress(Exception):
        return conferma_ruoli(request)
    return {}


def accesso_negato(request: HttpRequest, exception: Exception) -> HttpResponse:
    """A chi ha un ruolo globale non più valido nella sessione dice come riaverlo (D-82)."""
    return pagina_statica(
        request, "403.html", 403, conferma=_conferma(request), inviato=request.method == "POST"
    )


def csrf_non_valido(request: HttpRequest, reason: str = "") -> HttpResponse:
    """In CSRF_FAILURE_VIEW; il motivo lo registra già Django nel log."""
    return pagina_statica(request, "403_csrf.html", 403)


def pagina_non_trovata(request: HttpRequest, exception: Exception) -> HttpResponse:
    """Ciò che non si può vedere risponde 404: anche qui si propone di confermare il ruolo, qualunque
    sia l'indirizzo, così non si capisce se la pagina esiste."""
    return pagina_statica(request, "404.html", 404, conferma=_conferma(request))


def errore_interno(request: HttpRequest) -> HttpResponse:
    return pagina_statica(request, "500.html", 500)


def troppi_tentativi(
    request: HttpRequest, risposta: HttpResponse | None = None, credenziali: dict | None = None
) -> HttpResponse:
    """In AXES_LOCKOUT_CALLABLE e handler429 (limiti di allauth)."""
    return pagina_statica(request, "429.html", 429)
