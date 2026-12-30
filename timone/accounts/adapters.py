from typing import Any

from allauth.account.adapter import DefaultAccountAdapter

from timone.core.rete import ip_client


class TimoneAccountAdapter(DefaultAccountAdapter):
    def is_open_for_signup(self, request: Any) -> bool:
        return False  # nessuna registrazione in Timone (D-05)

    def _get_login_attempts_cache_key(self, request: Any, **credentials: Any) -> str:
        """Limite sulla password per email e indirizzo, come django-axes. Con la sola email chiunque
        la conosca potrebbe tenere fuori il superutente. Il limite sui codici TOTP resta per utente."""
        chiave = super()._get_login_attempts_cache_key(request, **credentials)
        return f"{chiave}|{ip_client(request)}"

    def get_client_ip(self, request: Any) -> str:
        return ip_client(request)
