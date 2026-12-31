"""Chiavi di account di servizio inventate al momento: mai una chiave vera nei test."""

import json
from functools import cache

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa


@cache
def _pem() -> str:
    return (
        rsa.generate_private_key(public_exponent=65537, key_size=2048)
        .private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        .decode()
    )


def chiave_finta(nome: str = "timone-email", **cambi: object) -> str:
    dati = {
        "type": "service_account",
        "project_id": "progetto-finto",
        "private_key_id": "abc123",
        "private_key": _pem(),
        "client_email": f"{nome}@progetto-finto.iam.gserviceaccount.com",
        "client_id": "1234567890",
        "token_uri": "https://oauth2.googleapis.com/token",
        "universe_domain": "googleapis.com",
        **cambi,
    }
    return json.dumps({k: v for k, v in dati.items() if v is not None})
