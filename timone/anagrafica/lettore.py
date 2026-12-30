"""Lettura del CSV «Ricerca Soci» di BuonaStrada (D-10): funzioni pure, senza database.

Trappole del formato: prima riga `sep=,`, BOM, valori `="..."` che possono contenere virgole,
virgola finale nelle sole righe dei dati. Nessuna riga si scarta in silenzio: quelle non
importabili diventano anomalie; quelle dei ragazzi si contano soltanto, senza conservare nulla.
"""

import datetime
import re
from collections import Counter
from dataclasses import dataclass

from django.core.exceptions import ValidationError
from django.core.validators import validate_email

from timone.organizzazione.models import normalizza

COLONNE = (
    "ANNO SCOUT",
    "CODICE SOCIO",
    "NOME",
    "COGNOME",
    "SESSO",
    "DATA NASCITA",
    "CODICE STATUS SOCIO",
    "CODICE FISCALE",
    "EMAIL",
    "CELLULARE",
    "CONSENSO 2A",
    "CONSENSO 2B",
    "CONSENSO 2C",
    "CONSENSO RIVISTE",
    "REGIONE",
    "ZONA",
    "GRUPPO",
    "ORDINALE",
    "BRANCA",
)
CONSENSI = {
    "CONSENSO 2A": "consenso_2a",
    "CONSENSO 2B": "consenso_2b",
    "CONSENSO 2C": "consenso_2c",
    "CONSENSO RIVISTE": "consenso_riviste",
}
ADULTI = "ADULTI"
RAGAZZI = frozenset({"BRANCA R/S", "BRANCA E/G", "BRANCA L/C"})

# Le virgolette chiudono il valore solo se seguite da una virgola o dalla fine della riga
_CAMPO = re.compile(r'=?"(.*?)"(?=,|$)|([^,]*)')
_CODICE_FISCALE = re.compile(
    r"[A-Z]{6}[0-9LMNP-V]{2}[A-EHLMPR-T][0-9LMNP-V]{2}[A-Z][0-9LMNP-V]{3}[A-Z]"
)
_ANNO = re.compile(r"(\d{4})(?:\s*[/-]\s*(\d{4}|\d{2}))?")


class FileNonValido(Exception):
    """Il file non è un export «Ricerca Soci» utilizzabile. Il messaggio è per l'utente."""


@dataclass(frozen=True)
class Riga:
    """Un adulto, con i valori già controllati."""

    numero: int
    codice: str
    nome: str
    cognome: str
    sesso: str
    data_nascita: datetime.date | None
    codice_fiscale: str
    email: str
    cellulare: str
    stato: str
    consenso_2a: bool
    consenso_2b: bool
    consenso_2c: bool
    consenso_riviste: bool
    zona: str
    gruppo: str
    ordinale: str

    @property
    def nome_completo(self) -> str:
        return f"{self.cognome} {self.nome}"


@dataclass(frozen=True)
class Anomalia:
    """`chi` è vuoto se la riga potrebbe essere di un ragazzo."""

    numero: int
    testo: str
    chi: str = ""
    codice: str = ""
    esclusa: bool = False  # la riga non viene importata


@dataclass(frozen=True)
class Lettura:
    anno: int
    righe: tuple[Riga, ...]
    anomalie: tuple[Anomalia, ...]
    ragazzi: int
    # Codici di tutti gli adulti letti, anche di righe escluse: chi c'è non va disattivato
    codici_presenti: frozenset[str]
    # Falso se una riga non importata non ha un codice leggibile: potrebbe essere chiunque
    presenze_certe: bool
    # Vero se il file contiene ragazzi, o righe che potrebbero esserlo
    forse_ragazzi: bool


def dividi(riga: str) -> list[str]:
    """I campi di una riga: `="ROSSI",05/03/1980,="A, B"` -> [ROSSI, 05/03/1980, A, B]."""
    campi, posizione = [], 0
    while True:
        trovato = _CAMPO.match(riga, posizione)
        assert trovato is not None  # la seconda alternativa accetta anche il vuoto
        valore = trovato[1] if trovato[1] is not None else trovato[2]
        campi.append(_pulisci(valore))
        posizione = trovato.end() + 1
        if posizione > len(riga):
            return campi


def _pulisci(valore: str) -> str:
    valore = valore.replace('""', '"')
    if valore.startswith('="') and valore.endswith('"') and len(valore) > 2:
        valore = valore[2:-1]  # programmi che, salvando di nuovo il file, raddoppiano le virgolette
    return re.sub(r"\s+", " ", valore).strip()


def _righe_del_file(contenuto: bytes) -> list[tuple[int, str]]:
    try:
        testo = contenuto.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise FileNonValido(
            "Il file non è in formato UTF-8. Carica il file scaricato da BuonaStrada senza "
            "aprirlo e salvarlo con un altro programma."
        ) from None
    if "\x00" in testo:
        raise FileNonValido("Il file non è un CSV: controlla di aver scelto quello giusto.")
    righe = [(n, r) for n, r in enumerate(re.split(r"\r\n|\r|\n", testo), 1) if r.strip(" ,")]
    if righe and righe[0][1].strip().strip('"').lower().startswith("sep="):
        if righe[0][1].strip().strip('"').rstrip(",").lower() not in ("sep=,", "sep="):
            raise FileNonValido("Il file usa un separatore diverso dalla virgola.")
        righe = righe[1:]
    return righe


def _intestazioni(riga: str) -> tuple[int, dict[str, int]]:
    nomi = [normalizza(c) for c in dividi(riga)]
    while nomi and not nomi[-1]:
        nomi.pop()
    quante = Counter(nomi)
    mancanti = [c for c in COLONNE if not quante[c]]
    if mancanti:
        raise FileNonValido(
            "Il file non è un export «Ricerca Soci» completo. Mancano le colonne: "
            + ", ".join(mancanti)
            + "."
        )
    doppie = [c for c in COLONNE if quante[c] > 1]
    if doppie:
        raise FileNonValido("Il file ha colonne ripetute: " + ", ".join(doppie) + ".")
    return len(nomi), {c: nomi.index(c) for c in COLONNE}


def _anno(testo: str) -> int | None:
    """«2027», «2026/2027» o «2026/27» -> 2027 (anno di chiusura, D-08)."""
    trovato = _ANNO.fullmatch(testo)
    if not trovato:
        return None
    primo = int(trovato[1])
    if trovato[2] is None:
        return primo
    secondo = int(trovato[2]) if len(trovato[2]) == 4 else primo // 100 * 100 + int(trovato[2])
    return secondo if secondo == primo + 1 else None


def _data(testo: str) -> datetime.date | None:
    try:
        giorno = datetime.datetime.strptime(testo, "%d/%m/%Y").date()  # noqa: DTZ007
    except ValueError:
        return None
    return giorno if giorno.year >= 1900 and giorno <= datetime.date.today() else None


def _email(testo: str) -> str | None:
    try:
        validate_email(testo)
    except ValidationError:
        return None
    return testo.lower() if len(testo) <= 254 else None


class _Lettore:
    def __init__(self) -> None:
        self.righe: list[Riga] = []
        self.anomalie: list[Anomalia] = []
        self.anni: Counter[int] = Counter()
        self.ragazzi = 0
        self.presenti: set[str] = set()
        self.presenze_certe = True
        self.forse_ragazzi = False

    def riga(self, numero: int, campi: list[str], n_colonne: int, dove: dict[str, int]) -> None:
        if len(campi) == n_colonne + 1 and not campi[-1]:
            campi = campi[:-1]
        if len(campi) != n_colonne:
            self.presenze_certe = False
            self.forse_ragazzi = True
            self.anomalie.append(
                Anomalia(
                    numero,
                    f"Riga non leggibile: {len(campi)} valori invece di {n_colonne}.",
                    esclusa=True,
                )
            )
            return
        v = {c: campi[i] for c, i in dove.items()}
        branca = normalizza(v["BRANCA"])
        if branca in RAGAZZI:
            self.ragazzi += 1
            self.forse_ragazzi = True
        elif branca == ADULTI:
            self.adulto(numero, v)
        else:
            # Potrebbe essere un ragazzo: nessun dato della riga, solo il numero
            self.presenze_certe = False
            self.forse_ragazzi = True
            self.anomalie.append(
                Anomalia(numero, "Branca vuota o sconosciuta: riga non importata.", esclusa=True)
            )

    def adulto(self, numero: int, v: dict[str, str]) -> None:
        codice = v["CODICE SOCIO"]
        chi = f"{v['COGNOME']} {v['NOME']}".strip()

        def segnala(testo: str, esclusa: bool = False) -> None:
            self.anomalie.append(Anomalia(numero, testo, chi[:200], codice[:20], esclusa))

        if not re.fullmatch(r"[0-9]{1,12}", codice):
            self.presenze_certe = False
            segnala("Codice socio vuoto o non valido: riga non importata.", True)
            return
        if codice in self.presenti:
            segnala("Codice socio ripetuto nel file: vale la prima riga.", True)
            return
        self.presenti.add(codice)

        motivi = []
        anno = _anno(v["ANNO SCOUT"])
        if anno is None:
            motivi.append("anno scout")
        else:
            self.anni[anno] += 1
        for colonna in ("NOME", "COGNOME", "GRUPPO"):
            if not v[colonna] or len(v[colonna]) > 100:
                motivi.append(colonna.lower())
        sesso, stato = v["SESSO"].upper(), v["CODICE STATUS SOCIO"].upper()
        if sesso not in ("M", "F"):
            motivi.append("sesso")
        if stato not in ("P", "R", "N"):
            motivi.append("stato del censimento")
        if "CAMPANIA" not in normalizza(v["REGIONE"]):
            motivi.append("regione (non è la Campania)")
        if not re.fullmatch(r"\S{1,10}", v["ORDINALE"]):
            motivi.append("ordinale del gruppo")
        regionale = normalizza(v["GRUPPO"]).startswith("COM REG ")
        if not regionale and (not v["ZONA"] or len(v["ZONA"]) > 100):
            motivi.append("zona")
        if motivi:
            segnala(f"Riga non importata, valori vuoti o non validi: {', '.join(motivi)}.", True)
            return

        nascita = _data(v["DATA NASCITA"])
        if nascita is None:
            segnala("Data di nascita vuota o non valida: resta vuota.")
        fiscale = v["CODICE FISCALE"].replace(" ", "").upper()
        if not _CODICE_FISCALE.fullmatch(fiscale):
            segnala(
                "Codice fiscale non valido: resta vuoto." if fiscale else "Codice fiscale vuoto."
            )
            fiscale = ""
        # BuonaStrada può mettere più indirizzi separati da «;»: vale il primo
        indirizzi = [e.strip() for e in v["EMAIL"].split(";") if e.strip()]
        if len(indirizzi) > 1:
            segnala("Più di un'email: vale la prima.")
        email = _email(indirizzi[0]) if indirizzi else ""
        if not email:
            segnala("Email vuota." if email == "" else "Email non valida: resta vuota.")
        cellulare = v["CELLULARE"]
        if len(cellulare) > 30:
            segnala("Cellulare non valido: resta vuoto.")
            cellulare = ""
        consensi = {}
        for colonna, campo in CONSENSI.items():
            valore = normalizza(v[colonna])
            if valore not in ("SI", "NO"):
                segnala(f"{colonna.capitalize()} vuoto o sconosciuto: vale NO.")
            consensi[campo] = valore == "SI"

        self.righe.append(
            Riga(
                numero=numero,
                codice=codice,
                nome=v["NOME"],
                cognome=v["COGNOME"],
                sesso=sesso,
                data_nascita=nascita,
                codice_fiscale=fiscale,
                email=email or "",
                cellulare=cellulare,
                stato=stato,
                zona="" if regionale else v["ZONA"],
                gruppo=v["GRUPPO"],
                ordinale=v["ORDINALE"].upper(),
                **consensi,
            )
        )

    def controlla_insieme(self) -> None:
        """Anomalie che si vedono solo confrontando le righe fra loro."""
        email = Counter(r.email for r in self.righe if r.email)
        fiscali = Counter(r.codice_fiscale for r in self.righe if r.codice_fiscale)
        gruppi: dict[str, Riga] = {}
        for r in self.righe:

            def segnala(testo: str, r: Riga = r) -> None:
                self.anomalie.append(Anomalia(r.numero, testo, r.nome_completo, r.codice))

            if email[r.email] > 1:
                segnala(f"Email usata da {email[r.email]} persone del file.")
            if fiscali[r.codice_fiscale] > 1:
                segnala(f"Codice fiscale presente in {fiscali[r.codice_fiscale]} righe del file.")
            primo = gruppi.setdefault(r.ordinale, r)
            if (normalizza(primo.gruppo), normalizza(primo.zona)) != (
                normalizza(r.gruppo),
                normalizza(r.zona),
            ):
                segnala(
                    f"L'ordinale {r.ordinale} ha un altro nome o un'altra zona alla riga "
                    f"{primo.numero}: per il gruppo vale quella."
                )


def leggi(contenuto: bytes, *, anno_massimo: int) -> Lettura:
    """Legge tutto il file. FileNonValido se non si può importare niente."""
    righe = _righe_del_file(contenuto)
    if not righe:
        raise FileNonValido("Il file è vuoto.")
    n_colonne, dove = _intestazioni(righe[0][1])
    lettore = _Lettore()
    for numero, testo in righe[1:]:
        lettore.riga(numero, dividi(testo), n_colonne, dove)
    if len(lettore.anni) > 1:
        raise FileNonValido(
            "Il file contiene più anni scout: "
            + ", ".join(str(a) for a in sorted(lettore.anni))
            + ". Esportane uno alla volta."
        )
    if not lettore.righe:
        # Solo i motivi: servono a capire se è cambiato il formato, senza mostrare dati
        motivi = list(dict.fromkeys(a.testo for a in lettore.anomalie))[:3]
        raise FileNonValido(" ".join(["Il file non contiene nessun capo importabile.", *motivi]))
    anno = next(iter(lettore.anni))
    if not 2000 <= anno <= anno_massimo:
        raise FileNonValido(f"Anno scout non plausibile: {anno}.")
    lettore.controlla_insieme()
    return Lettura(
        anno=anno,
        righe=tuple(lettore.righe),
        anomalie=tuple(sorted(lettore.anomalie, key=lambda a: a.numero)),
        ragazzi=lettore.ragazzi,
        codici_presenti=frozenset(lettore.presenti),
        presenze_certe=lettore.presenze_certe,
        forse_ragazzi=lettore.forse_ragazzi,
    )
