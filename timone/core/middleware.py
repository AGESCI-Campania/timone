"""Middleware di manutenzione: pagina statica 503 durante gli aggiornamenti."""

from collections.abc import Callable

from django.db import DatabaseError
from django.http import HttpRequest, HttpResponse

from .errori import pagina_statica

# Le pagine di accesso servono al superutente per entrare durante la manutenzione
PERCORSI_LIBERI = (
    "/healthz/",
    "/static/",
    "/favicon.ico",
    "/accesso-emergenza/",
    "/accounts/2fa/authenticate/",
    # Chi ha lanciato l'aggiornamento dal web ne segue l'avanzamento
    "/impostazioni/aggiornamenti/",
)


class ManutenzioneMiddleware:
    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        if not request.path.startswith(PERCORSI_LIBERI):
            from .models import Manutenzione

            try:
                stato = Manutenzione.objects.filter(pk=1).first()
            except DatabaseError:
                stato = None  # tabella non ancora creata (prima migrazione): nessun blocco
            if stato and stato.attiva and not request.user.is_superuser:
                risposta = pagina_statica(
                    request, "core/manutenzione.html", 503, messaggio=stato.messaggio
                )
                risposta["Retry-After"] = "120"
                risposta["Cache-Control"] = "no-store"
                return risposta
        return self.get_response(request)
