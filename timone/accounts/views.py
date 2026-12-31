from allauth.account.views import LoginView
from django.conf import settings
from django.contrib import messages
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme, urlencode
from django.views.decorators.http import require_safe

from timone.core.models import Impostazioni

from .inviti import PROVIDER


def collegamento_sestante(request: HttpRequest, successiva: str = "") -> str:
    """Indirizzo di avvio dell'accesso; vuoto se Sestante non è configurato."""
    if not settings.SOCIALACCOUNT_PROVIDERS:
        return ""
    if not url_has_allowed_host_and_scheme(
        successiva, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        successiva = "/"
    indirizzo = reverse("openid_connect_login", args=[PROVIDER])
    return f"{indirizzo}?{urlencode({'next': successiva})}"


@require_safe
def accesso(request: HttpRequest) -> HttpResponse:
    """Pagina di accesso degli utenti: solo Sestante (D-05)."""
    contesto = {
        "sestante": collegamento_sestante(request, request.GET.get("next", "")),
        "richieste_aperte": Impostazioni.corrente().richieste_accesso_aperte,
    }
    return render(request, "accounts/accesso.html", contesto)


@require_safe
def accesso_annullato(request: HttpRequest) -> HttpResponse:
    messages.info(request, "Accesso annullato.")
    return redirect("account_login")


class AccessoEmergenzaView(LoginView):
    """Accesso con password del superutente di emergenza; il TOTP lo chiede allauth.mfa."""

    template_name = "accounts/accesso_emergenza.html"


accesso_emergenza = AccessoEmergenzaView.as_view()
