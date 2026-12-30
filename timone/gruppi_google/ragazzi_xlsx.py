"""Il modello .xlsx delle liste temporanee E/G e il suo lettore (D-72). Funzioni pure."""

import io
import re
import zipfile
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

from timone.organizzazione.models import normalizza

# Intestazione -> campo di RagazzoInLista
COLONNE = {
    "Email": "email",
    "Codice socio": "codice_socio",
    "Nome": "nome",
    "Cognome": "cognome",
    "Sesso": "sesso",
    "Reparto": "reparto",
    "Gruppo": "gruppo",
    "Zona": "zona",
    "Squadriglia": "squadriglia",
}
FACOLTATIVE = {"squadriglia"}
RIGHE_MASSIME = 2000
DIMENSIONE_MASSIMA = 2 * 1024 * 1024
APERTO_MASSIMO = 50 * 1024 * 1024
TIPO = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


class FileNonValido(Exception):
    """Il file non è il modello compilato. Il messaggio è per l'utente."""


@dataclass(frozen=True)
class RigaRagazzo:
    riga: int
    email: str
    codice_socio: str
    nome: str
    cognome: str
    sesso: str
    reparto: str
    gruppo: str
    zona: str
    squadriglia: str = ""

    @property
    def dati(self) -> dict[str, str]:
        return {campo: getattr(self, campo) for campo in COLONNE.values()}


@dataclass
class Lettura:
    righe: list[RigaRagazzo] = field(default_factory=list)
    anomalie: list[tuple[int, str]] = field(default_factory=list)  # numero di riga e motivo


def modello() -> bytes:
    cartella = Workbook()
    foglio: Any = cartella.active
    foglio.title = "Esploratori e Guide"
    foglio.append(list(COLONNE))
    for n in range(1, len(COLONNE) + 1):
        foglio.cell(1, n).font = Font(bold=True)
        foglio.column_dimensions[get_column_letter(n)].width = 24
    foglio.freeze_panes = "A2"
    note = cartella.create_sheet("Istruzioni")
    for riga in (
        "Una riga per ogni Esploratore o Guida, nel foglio «Esploratori e Guide».",
        "Sono tutte obbligatorie tranne la Squadriglia. Sesso: M oppure F.",
        "Solo ragazze e ragazzi censiti e di almeno 14 anni.",
        "Non aggiungere altre colonne.",
        "Su Google arriva solo l'email. Un mese dopo la chiusura della lista si distrugge tutto.",
    ):
        note.append([riga])
    note.column_dimensions["A"].width = 100
    uscita = io.BytesIO()
    cartella.save(uscita)
    return uscita.getvalue()


def _testo(valore: Any) -> str:
    if valore is None:
        return ""
    if isinstance(valore, float) and valore.is_integer():
        valore = int(valore)
    return " ".join(str(valore).split())


def _tabella(contenuto: bytes) -> list[list[str]]:
    if len(contenuto) > DIMENSIONE_MASSIMA:
        raise FileNonValido("Il file è troppo grande.")
    try:
        with zipfile.ZipFile(io.BytesIO(contenuto)) as archivio:
            if sum(voce.file_size for voce in archivio.infolist()) > APERTO_MASSIMO:
                raise FileNonValido("Il file è troppo grande.")
        cartella = load_workbook(io.BytesIO(contenuto), read_only=True, data_only=True)
        foglio = cartella.worksheets[0]
        righe = []
        for riga in foglio.iter_rows(values_only=True):
            righe.append([_testo(v) for v in riga])
            if len(righe) > RIGHE_MASSIME + 1:
                raise FileNonValido(f"Il file ha più di {RIGHE_MASSIME} righe.")
        cartella.close()
    except FileNonValido:
        raise
    except Exception:  # openpyxl non ha un'eccezione sola per i file rovinati
        raise FileNonValido("Il file non è un .xlsx leggibile: usa il modello.") from None
    return righe


def leggi(contenuto: bytes) -> Lettura:
    righe = _tabella(contenuto)
    if not righe:
        raise FileNonValido("Il file è vuoto.")
    conosciute = {normalizza(nome): campo for nome, campo in COLONNE.items()}
    intestazioni = [normalizza(v) for v in righe[0]]
    estranee = [v for v in righe[0] if v and normalizza(v) not in conosciute]
    if estranee:
        raise FileNonValido("Ci sono colonne non previste: usa il modello senza aggiungerne.")
    mancanti = [nome for nome in COLONNE if normalizza(nome) not in intestazioni]
    if mancanti:
        raise FileNonValido(f"Mancano le colonne: {', '.join(mancanti)}.")
    if len([v for v in intestazioni if v]) != len(COLONNE):
        raise FileNonValido("Nel file c'è una colonna ripetuta.")

    lettura = Lettura()
    for numero, valori in enumerate(righe[1:], 2):
        if not any(valori):
            continue
        dati = {
            conosciute[nome]: valori[n] if n < len(valori) else ""
            for n, nome in enumerate(intestazioni)
            if nome
        }
        dati["email"] = dati["email"].lower()
        dati["sesso"] = dati["sesso"].upper()
        motivo = _problema(dati)
        if motivo:
            lettura.anomalie.append((numero, motivo))
        else:
            lettura.righe.append(RigaRagazzo(riga=numero, **dati))
    _togli_ripetuti(lettura)
    return lettura


def _problema(dati: dict[str, str]) -> str:
    vuote = [
        nome for nome, campo in COLONNE.items() if campo not in FACOLTATIVE and not dati[campo]
    ]
    if vuote:
        return f"manca: {', '.join(vuote).lower()}"
    try:
        validate_email(dati["email"])
    except ValidationError:
        return "email non valida"
    if not re.fullmatch(r"\d{1,12}", dati["codice_socio"]):
        return "codice socio non valido"
    if dati["sesso"] not in ("M", "F"):
        return "sesso: serve M oppure F"
    if len(dati["email"]) > 254 or any(len(v) > 100 for c, v in dati.items() if c != "email"):
        return "un valore è troppo lungo"
    return ""


def _togli_ripetuti(lettura: Lettura) -> None:
    ripetuti = _doppi(r.codice_socio for r in lettura.righe)
    fuori = [r for r in lettura.righe if r.codice_socio in ripetuti]
    lettura.righe = [r for r in lettura.righe if r.codice_socio not in ripetuti]
    lettura.anomalie += [(r.riga, "codice socio ripetuto") for r in fuori]
    lettura.anomalie.sort()


def _doppi(valori: Iterable[str]) -> set[str]:
    visti: set[str] = set()
    doppi: set[str] = set()
    for valore in valori:
        (doppi if valore in visti else visti).add(valore)
    return doppi
