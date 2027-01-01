"""Icone delle piattaforme: copie locali in `static/timone/img/piattaforme/<codice>.png`.

Mai da altri siti (CSP). Una piattaforma si aggiunge dal solo `.env`: senza il suo file si mostrano
le iniziali del nome.
"""

import re

from django.contrib.staticfiles import finders
from django.templatetags.static import static


def icona(codice: str) -> str:
    """L'indirizzo dell'icona, vuoto se la copia non c'è."""
    # Il codice diventa un nome di file: solo i caratteri di uno slug
    if not re.fullmatch(r"[a-z0-9_-]+", codice):
        return ""
    percorso = f"timone/img/piattaforme/{codice}.png"
    return static(percorso) if finders.find(percorso) else ""


def iniziali(nome: str) -> str:
    return "".join(parola[0] for parola in nome.split()[:2]).upper()
