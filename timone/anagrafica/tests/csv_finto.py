"""Costruisce un CSV «Ricerca Soci» con dati inventati, nel formato di BuonaStrada."""

from timone.anagrafica.lettore import COLONNE

# 85 colonne: quelle usate, sparse fra altre che Timone ignora
INTESTAZIONI = [f"ALTRA {n}" for n in range(1, 34)] + list(COLONNE)
INTESTAZIONI += [f"ALTRA {n}" for n in range(34, 85 - len(COLONNE) + 1)]
assert len(INTESTAZIONI) == 85

ADULTO = {
    "ANNO SCOUT": "2027",
    "CODICE SOCIO": "1001",
    "NOME": "Anna",
    "COGNOME": "Verdi",
    "SESSO": "F",
    "DATA NASCITA": "05/03/1980",
    "CODICE STATUS SOCIO": "R",
    "CODICE FISCALE": "VRDNNA80C45F839X",
    "EMAIL": "anna@example.org",
    "CELLULARE": "3330000001",
    "CONSENSO 2A": "SI",
    "CONSENSO 2B": "SI",
    "CONSENSO 2C": "NO",
    "CONSENSO RIVISTE": "SI",
    "REGIONE": "CAMPANIA",
    "ZONA": "ZONA HIRPINIA",
    "GRUPPO": "AVELLINO 1",
    "ORDINALE": "E0001",
    "BRANCA": "Adulti",
}

_LETTERE = "ABCDEFGHIJ"


def adulto(n: int, **valori: str) -> dict[str, str]:
    """Persona inventata numero `n`, con codice, nome, email e codice fiscale propri."""
    cifre = "".join(_LETTERE[int(c)] for c in f"{n:04d}")
    base = {
        "CODICE SOCIO": str(1000 + n),
        "NOME": f"Nome{cifre}",
        "COGNOME": f"Cognome{cifre}",
        "CODICE FISCALE": f"AA{cifre}80C45F839X",
        "EMAIL": f"persona{n}@example.org",
    }
    return {**ADULTO, **base, **{k.replace("_", " "): v for k, v in valori.items()}}


def ragazzo(n: int, branca: str = "Branca E/G") -> dict[str, str]:
    return {**adulto(n), "NOME": "Segretino", "COGNOME": "Minorenni", "BRANCA": branca}


def riga(valori: dict[str, str]) -> str:
    campi = []
    for colonna in INTESTAZIONI:
        valore = valori.get(colonna, "VIA ROMA, 1" if colonna == "ALTRA 1" else "")
        campi.append(valore if colonna == "DATA NASCITA" else f'="{valore}"')
    return ",".join(campi) + ","


def csv(*persone: dict[str, str], bom: bool = True, extra: tuple[str, ...] = ()) -> bytes:
    righe = ["sep=,", ",".join(INTESTAZIONI), *map(riga, persone), *extra]
    return ("\ufeff" if bom else "").encode() + ("\r\n".join(righe) + "\r\n").encode()
