"""Adapter di allauth: accesso con Sestante (D-05, D-06, contratto INTEGRAZIONE-SSO.md)."""

import logging
from typing import Any, NoReturn

from allauth.account.adapter import DefaultAccountAdapter
from allauth.account.internal.flows.login import get_authentication_records
from allauth.account.models import EmailAddress
from allauth.core import context as allauth_context
from allauth.core.exceptions import ImmediateHttpResponse
from allauth.mfa.adapter import DefaultMFAAdapter
from allauth.mfa.models import Authenticator
from allauth.socialaccount.adapter import DefaultSocialAccountAdapter
from allauth.socialaccount.models import SocialAccount
from django.contrib import messages
from django.db import transaction
from django.http import HttpResponseRedirect
from django.urls import reverse

from timone.core.rete import ip_client
from timone.core.storico import registra

from . import collegamenti, foto, inviti
from .models import User
from .ruoli import allinea_ruoli_globali, sincronizza_ruoli_da_incarichi

log = logging.getLogger("timone.accessi")

SESTANTE = inviti.PROVIDER
AIUTO = "Scrivi alla Segreteria regionale."


class TimoneAccountAdapter(DefaultAccountAdapter):
    def is_open_for_signup(self, request: Any) -> bool:
        return False  # nessuna registrazione in Timone (D-05)

    def login(self, request: Any, user: Any) -> None:
        # Le sessioni degli utenti normali non portano mai il backend dell'accesso con password
        if not hasattr(user, "backend") and not user.is_superuser:
            user.backend = "timone.accounts.backends.SestanteBackend"
        super().login(request, user)

    def _get_login_attempts_cache_key(self, request: Any, **credentials: Any) -> str:
        """Limite sulla password per email e indirizzo, come django-axes. Con la sola email chiunque
        la conosca potrebbe tenere fuori il superutente. Il limite sui codici TOTP resta per utente."""
        chiave = super()._get_login_attempts_cache_key(request, **credentials)
        return f"{chiave}|{ip_client(request)}"

    def get_client_ip(self, request: Any) -> str:
        return ip_client(request)


def sessione_da_sestante(request: Any, utente: Any) -> bool:
    """La sessione è stata aperta con Sestante (contratto § 6.4): conta il metodo usato ora, non
    l'esistenza di un account collegato."""
    return lettura_gruppi(request, utente) is not None


def lettura_gruppi(request: Any, utente: Any) -> float | None:
    """Quando, in questa sessione, Sestante ha mandato i gruppi di `utente`; None = mai. Conta il
    metodo usato davvero: chi è entrato in un altro modo non ha ruoli globali (D-82)."""
    return max(
        (
            float(prova.get("at") or 0)
            for prova in get_authentication_records(request, utente)
            if prova.get("method") == "socialaccount" and prova.get("provider") == SESTANTE
        ),
        default=None,
    )


def gruppi_ricevuti(extra_data: Any) -> list[Any]:
    dati = extra_data if isinstance(extra_data, dict) else {}
    dati = dati.get("userinfo") or dati.get("id_token") or {}
    gruppi = dati.get("groups") if isinstance(dati, dict) else None
    return gruppi if isinstance(gruppi, list) else []


def _torna_all_accesso(request: Any, messaggio: str) -> NoReturn:
    messages.error(request, messaggio)
    raise ImmediateHttpResponse(HttpResponseRedirect(reverse("account_login")))


class TimoneSocialAccountAdapter(DefaultSocialAccountAdapter):
    """Solo Sestante: crea l'utente al primo accesso o lo collega per email; a ogni accesso
    ricalcola i ruoli globali e la foto."""

    def is_open_for_signup(self, request: Any, sociallogin: Any) -> bool:
        return sociallogin.account.provider == SESTANTE

    def is_auto_signup_allowed(self, request: Any, sociallogin: Any) -> bool:
        return sociallogin.account.provider == SESTANTE

    def populate_user(self, request: Any, sociallogin: Any, data: Any) -> Any:
        """Primo momento utile per togliere il data-URI della foto: subito dopo allauth salva
        `extra_data` degli account già collegati."""
        sociallogin.foto_ricevuta = foto.estrai(sociallogin.account.extra_data)
        # Sestante manda nome e cognome insieme in `given_name`, senza `family_name`
        if not data.get("last_name") and data.get("name"):
            data = {**data, "first_name": ""}
        return super().populate_user(request, sociallogin, data)

    @transaction.atomic
    def pre_social_login(self, request: Any, sociallogin: Any) -> None:
        if sociallogin.account.provider != SESTANTE:
            _torna_all_accesso(request, "Accesso non riconosciuto.")
        if sociallogin.state.get("process") not in (None, "", "login"):
            # `?process=connect` collegherebbe un secondo account Sestante a chi è già entrato
            _torna_all_accesso(request, "Operazione non ammessa: accedi di nuovo.")
        indirizzi = sociallogin.email_addresses
        email = User.objects.normalize_email(indirizzi[0].email) if indirizzi else ""
        if not email:
            _torna_all_accesso(
                request, f"Il tuo account SSO AGESCI Campania non ha un'email. {AIUTO}"
            )
        for indirizzo in indirizzi:
            indirizzo.verified = True  # le verifica Sestante
        utente = self._utente(request, sociallogin, email)
        if utente is not None:
            self._allinea(utente, sociallogin)

    def _utente(self, request: Any, sociallogin: Any, email: str) -> User | None:
        """L'utente già presente a cui corrisponde l'accesso; None = primo accesso."""
        legato = bool(sociallogin.account.pk)  # riconosciuto dall'identificativo di Sestante
        con_email = list(User.objects.select_for_update().filter(email__iexact=email))
        utente = sociallogin.user if legato else next(iter(con_email), None)
        titolari = {u.pk for u in con_email} | set(
            EmailAddress.objects.filter(email__iexact=email).values_list("user_id", flat=True)
        )
        gia_di_altri = bool(titolari - {utente.pk if utente else None})
        if utente and not legato:
            # Un'email riassegnata a un'altra persona non deve aprire l'account di chi l'aveva prima
            gia_di_altri |= SocialAccount.objects.filter(user=utente, provider=SESTANTE).exists()
        if gia_di_altri:
            log.warning("Accesso con Sestante rifiutato: email già usata da un altro account")
            _torna_all_accesso(request, f"L'email {email} è già usata da un altro account. {AIUTO}")
        if utente and utente.is_superuser:
            log.warning("Accesso con Sestante rifiutato: email del superutente di emergenza")
            _torna_all_accesso(request, f"Questo account non può entrare con Sestante. {AIUTO}")
        if utente is None:
            return None
        if utente.email != email:
            registra("account.email_cambiata", utente, descrizione="Email cambiata su Sestante")
            utente.email = email
            utente.save(update_fields=["email"])
        EmailAddress.objects.filter(user=utente).exclude(email=email).delete()
        EmailAddress.objects.update_or_create(
            user=utente, email=email, defaults={"verified": True, "primary": True}
        )
        if not legato:
            # Il collegamento per email di allauth dipende da come Sestante dichiara la verifica
            # dell'indirizzo: qui lo si fa sempre, dopo i controlli di sopra
            sociallogin._did_authenticate_by_email = None
            sociallogin.connect(request, utente)
        sociallogin.user = utente
        return utente

    @transaction.atomic
    def save_user(self, request: Any, sociallogin: Any, form: Any = None) -> Any:
        """Primo accesso di una persona non ancora registrata."""
        utente = super().save_user(request, sociallogin, form=form)
        registra("account.creato", utente, descrizione="Primo accesso con Sestante")
        self._allinea(utente, sociallogin)
        return utente

    def _allinea(self, utente: User, sociallogin: Any) -> None:
        inviti.segna_usato(utente)
        if not collegamenti.collega_per_email(utente):
            sincronizza_ruoli_da_incarichi()
        allinea_ruoli_globali(utente, gruppi_ricevuti(sociallogin.account.extra_data))
        foto.allinea(utente, getattr(sociallogin, "foto_ricevuta", foto.FotoRicevuta()))

    def on_authentication_error(
        self,
        request: Any,
        provider: Any,
        error: Any = None,
        exception: Any = None,
        extra_context: Any = None,
    ) -> None:
        log.warning("Accesso con Sestante non riuscito: %s (%s)", error, type(exception).__name__)
        _torna_all_accesso(request, "L'accesso non è riuscito: riprova fra poco.")


class TimoneMFAAdapter(DefaultMFAAdapter):
    def is_mfa_enabled(self, user: Any, types: Any = None) -> bool:
        """Dopo l'accesso con Sestante niente secondo codice: lo chiede Sestante (D-06)."""
        richiesta = allauth_context.request
        if (
            richiesta is not None
            and not user.is_superuser
            and not richiesta.user.is_authenticated
            and sessione_da_sestante(richiesta, user)
        ):
            return False
        return super().is_mfa_enabled(user, types=types)

    def can_delete_authenticator(self, authenticator: Any) -> bool:
        if authenticator.user.is_superuser and authenticator.type == Authenticator.Type.TOTP:
            return False  # obbligatorio
        return super().can_delete_authenticator(authenticator)
