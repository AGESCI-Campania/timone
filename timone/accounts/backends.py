"""Accesso con password: solo per il superutente di emergenza (D-05)."""

from typing import Any

from allauth.account.auth_backends import AuthenticationBackend
from django.contrib.auth.backends import ModelBackend
from django.http import HttpRequest


class EmergenzaBackend(AuthenticationBackend):
    def authenticate(self, request: Any, **credentials: Any) -> Any:  # type: ignore[override]
        utente = super().authenticate(request, **credentials)
        return utente if utente is not None and utente.is_superuser else None


def email_del_tentativo(request: HttpRequest | None, credentials: dict | None = None) -> str:
    """Per django-axes: allauth passa l'email in `email` e nel form la chiama `login`."""
    dati = credentials or (request.POST if request is not None else {})
    return str(dati.get("email") or dati.get("login") or dati.get("username") or "").strip().lower()


class SestanteBackend(ModelBackend):
    """Sessioni aperte con Sestante: riconosce l'utente, ma non accetta mai credenziali."""

    def authenticate(self, request: Any, **credentials: Any) -> None:  # type: ignore[override]
        return None

    def has_perm(self, user_obj: Any, perm: str, obj: Any = None) -> bool:
        return False  # i permessi stanno tutti in `accounts.permessi`
