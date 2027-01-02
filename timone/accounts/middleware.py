"""Impersonificazione (D-07) e secondo fattore del superutente di emergenza (D-05).

Non basta che l'utente abbia un TOTP: deve averlo superato *questa* sessione. Altrimenti una
sessione aperta con la sola password prima dell'attivazione varrebbe anche dopo.
"""

from collections.abc import Callable
from functools import wraps
from typing import Any

from allauth.account.internal.flows.login import get_authentication_records
from allauth.mfa.models import Authenticator
from allauth.mfa.signals import authenticator_added
from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.signals import user_logged_out
from django.dispatch import receiver
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseRedirect
from django.http.response import HttpResponseBase
from django.urls import Resolver404, resolve, reverse
from hijack.signals import hijack_ended, hijack_started

from timone.core.storico import registra

from .adapters import lettura_gruppi
from .models import User
from .permessi import puo_impersonare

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
# [utente, momento]: hijack apre una sessione nuova e perde le prove di accesso di chi la usa
LETTURA_CONSERVATA = "lettura_gruppi"


@receiver(authenticator_added)
def segna_sessione(request: HttpRequest, authenticator: Authenticator, **kwargs: Any) -> None:
    if authenticator.type == Authenticator.Type.TOTP:
        request.session[TOTP_ATTIVATO_QUI] = True


def secondo_fattore_superato(request: HttpRequest) -> bool:
    return bool(request.session.get(TOTP_ATTIVATO_QUI)) or any(
        prova.get("method") == "mfa"
        for prova in get_authentication_records(request, request.user)  # type: ignore[arg-type]
    )


# --- Impersonificazione -------------------------------------------------------------------


def _conserva_lettura(request: HttpRequest, chi: Any, letta_in: Any) -> None:
    """Il tempo già passato continua a contare: entrare e uscire non allunga la durata."""
    lettura = getattr(letta_in, "lettura_gruppi", None)
    if lettura is not None:
        request.session[LETTURA_CONSERVATA] = [chi.pk, lettura]


def _lettura(request: HttpRequest, chi: Any) -> float | None:
    conservata = request.session.get(LETTURA_CONSERVATA)
    vista = lettura_gruppi(request, chi)
    if conservata and conservata[0] == chi.pk:
        return max(conservata[1], vista or 0)
    return vista


@receiver(hijack_started)
def _registra_inizio(request: HttpRequest, hijacker: Any, hijacked: Any, **kwargs: Any) -> None:
    registra("impersonificazione.inizio", hijacked, utente=hijacker)
    _conserva_lettura(request, hijacker, hijacker)


@receiver(hijack_ended)
def _registra_fine(request: HttpRequest, hijacker: Any, hijacked: Any, **kwargs: Any) -> None:
    registra("impersonificazione.fine", hijacked, utente=hijacker)
    _conserva_lettura(request, hijacker, getattr(hijacked, "utente_reale", None))
    if hijacker.is_superuser:
        # hijack apre una sessione nuova: il codice l'aveva superato quella di partenza
        request.session[TOTP_ATTIVATO_QUI] = True


@receiver(user_logged_out)
def _registra_uscita(request: HttpRequest, user: Any, **kwargs: Any) -> None:
    if reale := getattr(user, "utente_reale", None):
        registra("impersonificazione.fine", user, utente=reale, descrizione="Uscita")


class ImpersonificazioneMiddleware:
    """Mette in `request.user.utente_reale` chi sta agendo davvero e ricontrolla a ogni richiesta
    che possa ancora farlo: un ruolo revocato, sospeso o scaduto nella sessione chiude anche
    l'impersonificazione in corso. Mette anche, in `lettura_gruppi`, quando questa sessione ha letto i
    gruppi di Sestante: senza, `permessi` non fa valere i ruoli globali."""

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        storia = request.session.get("hijack_history")
        if storia and request.user.is_authenticated:
            reale = User.objects.filter(pk=storia[0], is_active=True).first()
            if reale is not None:
                reale.lettura_gruppi = _lettura(request, reale)  # type: ignore[attr-defined]
            if len(storia) != 1 or reale is None or not puo_impersonare(reale, request.user):
                logout(request)
                return HttpResponseRedirect(reverse("account_login"))
            request.user.utente_reale = reale  # type: ignore[union-attr, attr-defined]
        elif request.user.is_authenticated:
            request.user.lettura_gruppi = _lettura(request, request.user)  # type: ignore[union-attr, attr-defined]
        return self.get_response(request)


def non_per_altri(view: Callable[..., HttpResponseBase]) -> Callable[..., HttpResponseBase]:
    """Decoratore: scelte personali che nessuno può fare al posto di un altro."""

    @wraps(view)
    def controllata(request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponseBase:
        if request.method != "GET" and getattr(request.user, "utente_reale", None):
            messages.error(
                request, "Stai usando Timone al posto di un'altra persona: qui non puoi."
            )
            return HttpResponseRedirect(reverse("home"))
        return view(request, *args, **kwargs)

    return controllata


# --- Secondo fattore ----------------------------------------------------------------------


class SecondoFattoreMiddleware:
    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        if (
            request.path_info.startswith("/accounts/2fa/")
            and request.user.is_authenticated
            and not request.user.is_superuser
        ):
            raise Http404  # per tutti gli altri il secondo fattore è quello di Sestante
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
