from allauth.account.views import LoginView
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render


def accesso(request: HttpRequest) -> HttpResponse:
    """Pagina di accesso degli utenti. Il pulsante di Sestante arriva con il modulo accessi."""
    return render(request, "accounts/accesso.html")


class AccessoEmergenzaView(LoginView):
    """Accesso con password del superutente di emergenza; il TOTP lo chiede allauth.mfa."""

    template_name = "accounts/accesso_emergenza.html"


accesso_emergenza = AccessoEmergenzaView.as_view()
