"""Lettore del CSV «Ricerca Soci» di BuonaStrada per Rover e Scolte (D-10, D-49, D-71).

Funzioni pure: niente database, niente file, niente orologio. Dal file escono solo le colonne di
`COLONNE`: codice fiscale, indirizzi e dati dei genitori non si leggono nemmeno.

Trappole del formato: BOM, prima riga `sep=,`, valori `="…"` (il CSV standard li spezzerebbe alle
virgole interne) e una virgola finale nelle sole righe dei dati.
"""

import datetime
import re
from collections import Counter
from collections.abc import Collection, Iterator
from dataclasses import dataclass, field

from django.core.exceptions import ValidationError
from django.core.validators import validate_email

from timone.organizzazione.models import normalizza

ETA_MINIMA = 16
RIGHE_MASSIME = 100_000

COLONNE = (
    "ANNO SCOUT",
    "CODICE SOCIO",
    "NOME",
    "COGNOME",
    "SESSO",
    "DATA NASCITA",
    "STATUS SOCIO",
    "EMAIL",
    "CONSENSO 2A",
    "REGIONE",
    "ZONA",
    "GRUPPO",
    "ORDINALE",
    "BRANCA",
)
BRANCA_RS = "BRANCA R/S"
ALTRE_BRANCHE = {
    "BRANCA E/G": "Branca E/G",
    "BRANCA L/C": "Branca L/C",
    "ADULTI": "Adulti",
}
STATI = {"PRECENSITO", "RINNOVO ADESIONE", "NUOVA ADESIONE"}


class FileNonValido(Exception):
    """Il file non è una «Ricerca Soci» leggibile. Il messaggio è per l'utente."""


@dataclass(frozen=True)
class RigaGiovane:
    """Un Rover o una Scolta che si può salvare."""

    riga: int
    codice_socio: str
    nome: str
    cognome: str
    sesso: str
    data_nascita: datetime.date
    email: str
    anno_scout: int
    ordinale: str


@dataclass(frozen=True)
class Anomalia:
    """Riga lasciata fuori. Mai dati della persona: solo il numero della riga e il motivo."""

    riga: int
    motivo: str


@dataclass
class Lettura:
    anno_scout: int | None = None
    giovani: list[RigaGiovane] = field(default_factory=list)
    anomalie: list[Anomalia] = field(default_factory=list)
    # Righe di altre branche: contate e basta
    altre_branche: Counter[str] = field(default_factory=Counter)
    totale: int = 0


def eta(nascita: datetime.date, giorno: datetime.date) -> int:
    """Anni compiuti in quel giorno."""
    return giorno.year - nascita.year - ((giorno.month, giorno.day) < (nascita.month, nascita.day))


def nati_entro(giorno: datetime.date, anni: int = ETA_MINIMA) -> datetime.date:
    """Ultima data di nascita di chi in quel giorno ha già compiuto gli anni indicati."""
    try:
        return giorno.replace(year=giorno.year - anni)
    except ValueError:  # 29 febbraio
        return datetime.date(giorno.year - anni, 2, 28)


def dividi(testo: str) -> list[str]:
    """I campi di una riga. `="a, b"` è un campo solo; `""` dentro le virgolette è una virgoletta."""
    campi, i = [], 0
    while True:
        if testo.startswith('="', i) or testo.startswith('"', i):
            i += 2 if testo[i] == "=" else 1
            valore = []
            while i < len(testo):
                if testo[i] != '"':
                    valore.append(testo[i])
                elif i + 1 == len(testo) or testo[i + 1] == ",":
                    break
                else:
                    valore.append('"')
                    i += testo[i + 1] == '"'
                i += 1
            else:
                raise ValueError("virgolette non chiuse")
            campi.append("".join(valore))
            i += 1
        else:
            fine = testo.find(",", i)
            fine = len(testo) if fine < 0 else fine
            campi.append(testo[i:fine])
            i = fine
        if i >= len(testo):
            return campi
        i += 1  # la virgola


def _righe(contenuto: bytes) -> tuple[list[str], Iterator[tuple[int, str]]]:
    """Intestazioni e righe dei dati, con il loro numero nel file."""
    try:
        testo = contenuto.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise FileNonValido("Il file non è un CSV in formato UTF-8.") from None
    righe = [riga.rstrip("\r") for riga in testo.split("\n")]
    inizio = 1 if re.fullmatch(r'"?sep=,"?', righe[0].strip(), re.IGNORECASE) else 0
    if len(righe) > RIGHE_MASSIME:
        raise FileNonValido("Il file ha troppe righe.")
    if len(righe) <= inizio or not righe[inizio].strip():
        raise FileNonValido("Il file è vuoto.")
    try:
        intestazioni = [normalizza(c) for c in dividi(righe[inizio])]
    except ValueError:
        raise FileNonValido("La riga delle intestazioni non si legge.") from None
    while intestazioni and not intestazioni[-1]:
        intestazioni.pop()
    dati = ((n, riga) for n, riga in enumerate(righe, 1) if n > inizio + 1 and riga.strip())
    return intestazioni, dati


def _anno(testo: str) -> int | None:
    """`2027`, `2026/27` o `2026/2027`: sempre l'anno di chiusura (D-08)."""
    trovato = re.fullmatch(r"(\d{4})(?:\s*[/-]\s*(\d{2}|\d{4}))?", testo)
    if not trovato:
        return None
    primo, secondo = int(trovato[1]), trovato[2]
    if secondo is None:
        return primo
    return primo + 1 if int(secondo) % 100 == (primo + 1) % 100 else None


def _data(testo: str) -> datetime.date | None:
    try:
        return datetime.datetime.strptime(testo, "%d/%m/%Y").date()
    except ValueError:
        return None


def _email_valida(testo: str) -> bool:
    try:
        validate_email(testo)
    except ValidationError:
        return False
    return len(testo) <= 254


def leggi(
    contenuto: bytes,
    *,
    oggi: datetime.date,
    gruppi: dict[str, frozenset[str]],
    zone: Collection[str],
) -> Lettura:
    """Le righe da salvare, le anomalie e i conteggi.

    `gruppi`: ordinale -> nomi della sua zona, ufficiale ed equivalenti, già normalizzati.
    `zone`: tutti i nomi di zona conosciuti, già normalizzati.
    """
    intestazioni, righe = _righe(contenuto)
    mancanti = [c for c in COLONNE if c not in intestazioni]
    if mancanti:
        raise FileNonValido(
            f"Non è una «Ricerca Soci» di BuonaStrada: mancano le colonne {', '.join(mancanti)}."
        )
    if any(intestazioni.count(c) > 1 for c in COLONNE):
        raise FileNonValido("Nel file c'è una colonna ripetuta.")
    posizioni = {c: intestazioni.index(c) for c in COLONNE}

    lettura = Lettura()
    anni: set[int] = set()
    for numero, testo in righe:
        lettura.totale += 1
        try:
            campi = dividi(testo)
        except ValueError:
            campi = []
        if len(campi) == len(intestazioni) + 1 and not campi[-1].strip():
            campi.pop()  # la virgola finale
        if len(campi) != len(intestazioni):
            lettura.anomalie.append(Anomalia(numero, "numero di colonne sbagliato"))
            continue
        valori = {c: " ".join(campi[p].split()) for c, p in posizioni.items()}
        branca = normalizza(valori["BRANCA"])
        if branca in ALTRE_BRANCHE:
            lettura.altre_branche[ALTRE_BRANCHE[branca]] += 1
            continue
        esito = _giovane(numero, valori, branca, oggi=oggi, gruppi=gruppi, zone=zone)
        if isinstance(esito, str):
            lettura.anomalie.append(Anomalia(numero, esito))
        else:
            lettura.giovani.append(esito)
            anni.add(esito.anno_scout)

    if len(anni) > 1:
        raise FileNonValido("Nel file ci sono più anni scout: esportane uno per volta.")
    lettura.anno_scout = next(iter(anni), None)
    _togli_ripetuti(lettura)
    return lettura


def _giovane(
    numero: int,
    valori: dict[str, str],
    branca: str,
    *,
    oggi: datetime.date,
    gruppi: dict[str, frozenset[str]],
    zone: Collection[str],
) -> RigaGiovane | str:
    """La riga da salvare, oppure il motivo per cui resta fuori."""
    if branca != BRANCA_RS:
        return "branca mancante o sconosciuta"
    nascita = _data(valori["DATA NASCITA"])
    if nascita is None or nascita > oggi:
        return "data di nascita mancante o non valida"
    if eta(nascita, oggi) < ETA_MINIMA:
        return f"meno di {ETA_MINIMA} anni"
    if normalizza(valori["CONSENSO 2A"]) != "SI":
        return "consenso per iscrizione e attività diverso da SI"
    if normalizza(valori["STATUS SOCIO"]) not in STATI:
        return "stato del censimento sconosciuto"
    anno = _anno(valori["ANNO SCOUT"])
    if anno is None:
        return "anno scout mancante o non valido"
    if not re.fullmatch(r"\d{1,12}", valori["CODICE SOCIO"]):
        return "codice socio mancante o non valido"
    if not valori["NOME"] or not valori["COGNOME"]:
        return "nome o cognome mancante"
    if len(valori["NOME"]) > 100 or len(valori["COGNOME"]) > 100:
        return "nome o cognome troppo lungo"
    if valori["SESSO"].upper() not in ("M", "F"):
        return "sesso mancante o non valido"
    if normalizza(valori["ZONA"]) not in zone:
        return "zona sconosciuta: aggiungila alla struttura o fra i nomi equivalenti"
    ordinale = valori["ORDINALE"].upper()
    if ordinale not in gruppi:
        return "gruppo sconosciuto: l'ordinale non è nella struttura"
    if normalizza(valori["ZONA"]) not in gruppi[ordinale]:
        return "il gruppo risulta in un'altra zona"
    # BuonaStrada può mettere più indirizzi separati da «;»: vale il primo
    email = valori["EMAIL"].lower().split(";")[0].strip()
    if email and not _email_valida(email):
        return "indirizzo email non valido"
    return RigaGiovane(
        riga=numero,
        codice_socio=valori["CODICE SOCIO"],
        nome=valori["NOME"],
        cognome=valori["COGNOME"],
        sesso=valori["SESSO"].upper(),
        data_nascita=nascita,
        email=email,
        anno_scout=anno,
        ordinale=ordinale,
    )


def _togli_ripetuti(lettura: Lettura) -> None:
    """Un codice socio su più righe: se i dati coincidono vale la prima, altrimenti nessuna."""
    per_codice: dict[str, list[RigaGiovane]] = {}
    for giovane in lettura.giovani:
        per_codice.setdefault(giovane.codice_socio, []).append(giovane)
    lettura.giovani = []
    for uguali in per_codice.values():
        dati = {(*vars(g).values(),)[1:] for g in uguali}
        if len(dati) == 1:
            lettura.giovani.append(uguali[0])
            fuori, motivo = uguali[1:], "riga ripetuta"
        else:
            fuori, motivo = uguali, "codice socio ripetuto con dati diversi"
        lettura.anomalie += [Anomalia(g.riga, motivo) for g in fuori]
    lettura.anomalie.sort(key=lambda a: a.riga)
