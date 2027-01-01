"""Indirizzi delle guide: un solo posto, così un test controlla che portino a titoli che esistono.

- `email.md#2-server-smtp`: guida tecnica, un file di docs/ su GitHub;
- `manuale:impostazioni#generale`: pagina del manuale d'uso, su Read the Docs.
"""

from .menu import MANUALE

TECNICHE = "https://github.com/AGESCI-Campania/timone/blob/main/docs/"
PREFISSO_MANUALE = "manuale:"


def indirizzo(riferimento: str) -> str:
    if not riferimento.startswith(PREFISSO_MANUALE):
        return f"{TECNICHE}{riferimento}"
    pagina, cancelletto, ancora = riferimento.removeprefix(PREFISSO_MANUALE).partition("#")
    return f"{MANUALE}{pagina}.html{cancelletto}{ancora}"
