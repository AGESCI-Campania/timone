"""Secondo fattore obbligatorio per il superutente di emergenza (D-05).

Non basta che l'utente abbia un TOTP: deve averlo superato *questa* sessione. Altrimenti una
sessione aperta con la sola password prima dell'attivazione varrebbe anche dopo.
"""

from collections.abc import Callable
from typing import Any

from allauth.account.internal.flows.login import get_authentication_records
from allauth.mfa.models import Authenticator
from allauth.mfa.signals import authenticator_added
from django.contrib.auth import logout
from django.dispatch import receiver
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.urls import Resolver404, resolve, reverse

VISTE_LIBERE = {
    "mfa_activate_totp",
    "account_reauthenticate",
    "account_logout",
    "healthz",
    "favicon",
    "manifest",
    "service_worker",
    "senza_rete",
}
# Nella sessione che ha attivato il TOTP (per farlo ha inserito un codice valido)
TOTP_ATTIVATO_QUI = "totp_attivato_qui"


@receiver(authenticator_added)
def segna_sessione(request: HttpRequest, authenticator: Authenticator, **kwargs: Any) -> None:
    if authenticator.type == Authenticator.Type.TOTP:
        request.session[TOTP_ATTIVATO_QUI] = True


def secondo_fattore_superato(request: HttpRequest) -> bool:
    return bool(request.session.get(TOTP_ATTIVATO_QUI)) or any(
        prova.get("method") == "mfa"
        for prova in get_authentication_records(request, request.user)  # type: ignore[arg-type]
    )


class SecondoFattoreMiddleware:
    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        if (
            request.user.is_authenticated
            and request.user.is_superuser
            and not self._libera(request)
        ):
            if not Authenticator.objects.filter(
                user=request.user, type=Authenticator.Type.TOTP
            ).exists():
                return HttpResponseRedirect(reverse("mfa_activate_totp"))
            if not secondo_fattore_superato(request):
                logout(request)
                return HttpResponseRedirect(reverse("account_login"))
        return self.get_response(request)

    @staticmethod
    def _libera(request: HttpRequest) -> bool:
        try:
            return resolve(request.path_info).url_name in VISTE_LIBERE
        except Resolver404:
            return False
