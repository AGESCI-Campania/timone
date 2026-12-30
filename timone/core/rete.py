"""Indirizzo del client dietro il reverse proxy (A-03)."""

from django.conf import settings
from django.http import HttpRequest


def ip_client(request: HttpRequest) -> str:
    """IP del client, usato da django-axes e dai limiti di allauth.

    In produzione la catena è Caddy → nginx interno: nginx aggiunge a X-Forwarded-For l'indirizzo
    di Caddy, quindi il client è il penultimo valore. Quelli prima li può scrivere chiunque.
    """
    if settings.DIETRO_PROXY:
        valori = [
            v.strip() for v in request.META.get("HTTP_X_FORWARDED_FOR", "").split(",") if v.strip()
        ]
        if valori:
            return valori[-2] if len(valori) >= 2 else valori[-1]
    return request.META.get("REMOTE_ADDR", "")
