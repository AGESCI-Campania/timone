"""Cifratura dei valori riservati nel database: IBAN (D-22) e chiavi OneSignal (D-47)."""

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.utils.crypto import salted_hmac


class ValoreIllegibile(Exception):
    """Il valore non si decifra con la chiave attuale. Il messaggio non contiene mai il valore."""


def _fernet() -> Fernet:
    if not settings.TIMONE_CHIAVE_CIFRATURA:
        raise ImproperlyConfigured("Manca TIMONE_CHIAVE_CIFRATURA.")
    chiave = hashlib.sha256(settings.TIMONE_CHIAVE_CIFRATURA.encode()).digest()
    return Fernet(base64.urlsafe_b64encode(chiave))


def impronta(uso: str, valore: str) -> str:
    """Riconosce un valore senza conservarlo. Usa la chiave di cifratura, che non si cambia mai:
    con un'altra non si riconoscerebbe più."""
    if not settings.TIMONE_CHIAVE_CIFRATURA:
        raise ImproperlyConfigured("Manca TIMONE_CHIAVE_CIFRATURA.")
    return salted_hmac(
        uso, valore, secret=settings.TIMONE_CHIAVE_CIFRATURA, algorithm="sha256"
    ).hexdigest()


def cifra(valore: str) -> str:
    return _fernet().encrypt(valore.encode()).decode() if valore else ""


def decifra(cifrato: str) -> str:
    if not cifrato:
        return ""
    try:
        return _fernet().decrypt(cifrato.encode()).decode()
    except InvalidToken:
        raise ValoreIllegibile("Valore cifrato con un'altra chiave.") from None
