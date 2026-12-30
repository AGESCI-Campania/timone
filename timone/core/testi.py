"""Testi delle email modificabili dalla segreteria (D-75).

Ogni modulo registra i propri modelli in `ready()` con `registra_modello`. Nei testi le variabili si
scrivono `{nome}`: la sostituzione è testuale, in un solo passaggio. Non è un linguaggio di
template: non legge attributi, non chiama funzioni e non interpreta i valori inseriti.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass, field

from django.utils.html import escape
from django.utils.safestring import SafeString, mark_safe

_VARIABILE = re.compile(r"\{([a-z][a-z0-9_]*)\}")
_COLLEGAMENTO = re.compile(r"https?://[^\s<>&]+(?:&amp;[^\s<>&]+)*")


@dataclass(frozen=True)
class Variabile:
    descrizione: str
    esempio: str
    obbligatoria: bool = False  # se manca dal testo l'email non serve a nulla (es. il link)


NOME = Variabile("Nome di chi riceve l'email", "Anna")


@dataclass(frozen=True)
class ModelloTesto:
    """`nome` è il titolo mostrato alla segreteria. `{nome}` è sempre ammesso."""

    codice: str
    nome: str
    oggetto: str
    corpo: str
    variabili: Mapping[str, Variabile] = field(default_factory=dict, hash=False)

    @property
    def ammesse(self) -> dict[str, Variabile]:
        return {"nome": NOME, **self.variabili}

    @property
    def esempi(self) -> dict[str, str]:
        return {chiave: v.esempio for chiave, v in self.ammesse.items()}


_MODELLI: dict[str, ModelloTesto] = {}


def controlla(modello: ModelloTesto, oggetto: str, corpo: str) -> list[str]:
    """Errori da mostrare a chi modifica il testo; lista vuota se va bene."""
    errori = []
    if not oggetto.strip() or not corpo.strip():
        errori.append("Oggetto e testo sono obbligatori.")
    usate = set(_VARIABILE.findall(oggetto)) | set(_VARIABILE.findall(corpo))
    if ignote := sorted(usate - set(modello.ammesse)):
        errori.append("Variabili non ammesse: " + ", ".join(f"{{{v}}}" for v in ignote) + ".")
    for chiave, variabile in modello.ammesse.items():
        if variabile.obbligatoria and f"{{{chiave}}}" not in corpo:
            errori.append(f"Nel testo manca {{{chiave}}}, che è indispensabile.")
    return errori


def registra_modello(modello: ModelloTesto) -> None:
    if errori := controlla(modello, modello.oggetto, modello.corpo):
        raise ValueError(f"Testo {modello.codice}: {' '.join(errori)}")
    _MODELLI[modello.codice] = modello


def modelli() -> list[ModelloTesto]:
    return sorted(_MODELLI.values(), key=lambda m: m.nome)


def modello(codice: str) -> ModelloTesto | None:
    return _MODELLI.get(codice)


def testo_attuale(m: ModelloTesto) -> tuple[str, str]:
    from .models import TestoEmail

    cambiato = TestoEmail.objects.filter(codice=m.codice).first()
    return (cambiato.oggetto, cambiato.corpo) if cambiato else (m.oggetto, m.corpo)


def sostituisci(testo: str, valori: Mapping[str, object]) -> str:
    """Una variabile senza valore resta vuota: meglio un'email incompleta che nessuna email."""
    return _VARIABILE.sub(lambda trovata: str(valori.get(trovata[1], "")), testo)


def in_html(testo: str) -> SafeString:
    """Paragrafi e collegamenti http(s); tutto il resto è testo, mai HTML."""
    paragrafi = []
    for blocco in re.split(r"\n\s*\n", testo.replace("\r\n", "\n").strip()):
        sicuro = _COLLEGAMENTO.sub(_collega, str(escape(blocco.strip())))
        paragrafi.append(f"<p>{sicuro.replace(chr(10), '<br>')}</p>")
    return mark_safe("\n".join(paragrafi))  # noqa: S308 - ogni blocco è passato da escape


def _collega(trovato: re.Match[str]) -> str:
    url = trovato[0]
    pulito = url.rstrip(".,;:!?)")
    return f'<a href="{pulito}">{pulito}</a>{url[len(pulito) :]}'


def componi(m: ModelloTesto, oggetto: str, corpo: str, valori: Mapping[str, object]):
    """(oggetto, testo semplice, HTML)."""
    testo = sostituisci(corpo, valori).strip()
    riga = " ".join(sostituisci(oggetto, valori).split())  # mai a capo nell'intestazione
    return riga, testo, in_html(testo)
