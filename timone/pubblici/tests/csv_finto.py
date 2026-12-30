"""Una «Ricerca Soci» inventata, con le stranezze del file vero: BOM, `sep=,`, `="…"`, 85 colonne."""

import datetime

from timone.pubblici.ricerca_soci import COLONNE

SENSIBILI = {
    "CODICE FISCALE": "XXXFSC00X00X000X",
    "INDIRIZZO": "Via Segreta 3, interno 4",
    "GENITORE 1": "Genitore Riservato",
    "EMAIL GENITORE 1": "genitore@example.org",
}
_ALTRE = [f"COLONNA {n}" for n in range(1, 85 - len(COLONNE) - len(SENSIBILI) - 1 + 1)]
INTESTAZIONI = [*COLONNE[:6], *SENSIBILI, *COLONNE[6:], "TIPO UNITA", *_ALTRE]
assert len(INTESTAZIONI) == 85


def persona(numero: int, **campi: str) -> dict[str, str]:
    """Una Scolta di 17 anni con il consenso. Le chiavi in `campi` usano _ al posto dello spazio."""
    nascita = datetime.date.today() - datetime.timedelta(days=365 * 17 + 30)
    base = {
        "ANNO SCOUT": "2027",
        "CODICE SOCIO": str(1_000_000 + numero),
        "NOME": f"Nome{numero}",
        "COGNOME": f"Cognome{numero}",
        "SESSO": "F",
        "DATA NASCITA": nascita.strftime("%d/%m/%Y"),
        "STATUS SOCIO": "RINNOVO ADESIONE",
        "EMAIL": f"rs{numero}@example.org",
        "CONSENSO 2A": "SI",
        "REGIONE": "CAMPANIA",
        "ZONA": "ZONA PROVA",
        "GRUPPO": "PROVA 1",
        "ORDINALE": "Z0001",
        "BRANCA": "Branca R/S",
        "TIPO UNITA": "Clan",
        **SENSIBILI,
    }
    return {**base, **{chiave.replace("_", " "): v for chiave, v in campi.items()}}


def csv(*righe: dict[str, str], bom: bool = True, fine: str = "\r\n") -> bytes:
    def campo(nome: str, valore: str) -> str:
        return valore if nome == "DATA NASCITA" else f'="{valore}"'

    testo = [
        "sep=,",
        ",".join(INTESTAZIONI),
        *(",".join(campo(c, r.get(c, "")) for c in INTESTAZIONI) + "," for r in righe),
    ]
    return ("\ufeff" * bom + fine.join(testo) + fine).encode()
