"""Lettura del CSV: funzioni pure, nessun database."""

import datetime

import pytest

from timone.anagrafica.lettore import FileNonValido, dividi, leggi

from .csv_finto import INTESTAZIONI, adulto, csv, ragazzo, riga


def lettura(*persone, **opzioni):
    return leggi(csv(*persone, **opzioni), anno_massimo=2028)


def messaggi(esito):
    return [a.testo for a in esito.anomalie]


@pytest.mark.parametrize(
    ("testo", "campi"),
    [
        ('="ROSSI",05/03/1980,="A, B",', ["ROSSI", "05/03/1980", "A, B", ""]),
        ('="",=""', ["", ""]),
        ('="LOC. "IL PINO"",="X"', ['LOC. "IL PINO"', "X"]),
        ('="L ""ALTRO""",="X"', ['L "ALTRO"', "X"]),
        ('"=""ROSSI""",="  D\'  ORTA "', ["ROSSI", "D' ORTA"]),
        ("", [""]),
    ],
)
def test_dividi(testo, campi):
    assert dividi(testo) == campi


@pytest.mark.parametrize("bom", [True, False])
def test_formato_reale(bom):
    assert len(dividi(riga(adulto(1)))) == 86 and len(INTESTAZIONI) == 85
    esito = lettura(adulto(1), bom=bom)
    (uno,) = esito.righe
    assert esito.anno == 2027 and esito.anomalie == () and not esito.forse_ragazzi
    assert (uno.numero, uno.codice, uno.sesso, uno.stato) == (3, "1001", "F", "R")
    assert uno.data_nascita == datetime.date(1980, 3, 5)
    assert (uno.consenso_2a, uno.consenso_2b, uno.consenso_2c, uno.consenso_riviste) == (
        True,
        True,
        False,
        True,
    )


def test_ragazzi_solo_contati():
    esito = lettura(adulto(1), ragazzo(2), ragazzo(3, "Branca L/C"), ragazzo(4, "Branca R/S"))
    assert (len(esito.righe), esito.ragazzi, esito.forse_ragazzi) == (1, 3, True)
    assert "Segretino" not in repr(esito) and "Minorenni" not in repr(esito)
    assert esito.presenze_certe


def test_branca_sconosciuta_senza_dati_nell_anomalia():
    esito = lettura(adulto(1), ragazzo(2, "Branca Nuova"))
    (anomalia,) = esito.anomalie
    assert anomalia.esclusa and anomalia.numero == 4 and not anomalia.chi and not anomalia.codice
    assert "Segretino" not in repr(esito)
    assert esito.forse_ragazzi and not esito.presenze_certe


def test_riga_illeggibile_segnalata():
    esito = lettura(adulto(1), extra=('="solo",="tre",="campi"',))
    (anomalia,) = esito.anomalie
    assert "Riga non leggibile" in anomalia.testo and anomalia.esclusa
    assert esito.forse_ragazzi and not esito.presenze_certe


def test_valori_non_obbligatori_sbagliati_restano_vuoti():
    esito = lettura(
        adulto(
            1,
            DATA_NASCITA="31/02/1980",
            CODICE_FISCALE="ABC",
            EMAIL="non-valida",
            CONSENSO_2C="FORSE",
        ),
        adulto(2, EMAIL="", CODICE_FISCALE="aaaaac80c45f839x"),
    )
    primo, secondo = esito.righe
    assert (primo.data_nascita, primo.codice_fiscale, primo.email) == (None, "", "")
    assert primo.consenso_2c is False
    assert secondo.codice_fiscale == "AAAAAC80C45F839X"
    assert len(esito.anomalie) == 5 and not any(a.esclusa for a in esito.anomalie)


def test_email_e_codice_fiscale_condivisi():
    esito = lettura(
        adulto(1, EMAIL="Casa@example.org", CODICE_FISCALE="AAAAAA80C45F839X"),
        adulto(2, EMAIL="casa@example.org", CODICE_FISCALE="AAAAAA80C45F839X"),
    )
    assert len(esito.righe) == 2
    assert messaggi(esito).count("Email usata da 2 persone del file.") == 2
    assert messaggi(esito).count("Codice fiscale presente in 2 righe del file.") == 2


@pytest.mark.parametrize(
    ("campo", "valore", "motivo"),
    [
        ("SESSO", "X", "sesso"),
        ("CODICE_STATUS_SOCIO", "Z", "stato del censimento"),
        ("COGNOME", "", "cognome"),
        ("ORDINALE", "", "ordinale"),
        ("ZONA", "", "zona"),
        ("REGIONE", "LAZIO", "regione"),
        ("ANNO_SCOUT", "boh", "anno scout"),
    ],
)
def test_riga_esclusa_ma_presente(campo, valore, motivo):
    esito = lettura(adulto(1), adulto(2, **{campo: valore}))
    (anomalia,) = esito.anomalie
    assert anomalia.esclusa and motivo in anomalia.testo and anomalia.codice == "1002"
    assert len(esito.righe) == 1
    assert "1002" in esito.codici_presenti and esito.presenze_certe


def test_codice_mancante_o_ripetuto():
    esito = lettura(adulto(1), adulto(1, NOME="Altra"), adulto(2, CODICE_SOCIO="abc"))
    assert [r.numero for r in esito.righe] == [3]
    assert "ripetuto" in messaggi(esito)[0] and "vuoto o non valido" in messaggi(esito)[1]
    assert not esito.presenze_certe


def test_comitato_regionale_senza_zona():
    esito = lettura(adulto(1, GRUPPO="COM REG CAMPANIA", ZONA=""))
    assert esito.righe[0].zona == "" and not esito.anomalie


def test_stesso_ordinale_con_nomi_diversi():
    esito = lettura(adulto(1), adulto(2, GRUPPO="AVELLINO 9"))
    assert "L'ordinale E0001 ha un altro nome" in messaggi(esito)[0]


@pytest.mark.parametrize("scritto", ["2027", "2026/2027", "2026/27", "2026-2027"])
def test_anno_di_chiusura(scritto):
    assert lettura(adulto(1, ANNO_SCOUT=scritto)).anno == 2027


@pytest.mark.parametrize(
    ("contenuto", "messaggio"),
    [
        (b"", "vuoto"),
        ("città".encode("latin-1"), "UTF-8"),
        (b"PK\x03\x04\x00", "non è un CSV"),
        (b"sep=;\r\nA;B\r\n", "separatore"),
        (b"sep=,\r\nNOME,COGNOME\r\n", "Mancano le colonne"),
        (csv(), "nessun capo"),
        (csv(ragazzo(1)), "nessun capo"),
        (csv(adulto(1), adulto(2, ANNO_SCOUT="2026")), "più anni scout"),
        (csv(adulto(1, ANNO_SCOUT="2035")), "non plausibile"),
        (csv(adulto(1)).replace(b"ALTRA 1,", b"ZONA,"), "colonne ripetute"),
        (csv(adulto(1, REGIONE="LAZIO")), "regione"),
    ],
)
def test_file_rifiutati(contenuto, messaggio):
    with pytest.raises(FileNonValido, match=messaggio):
        leggi(contenuto, anno_massimo=2028)


def test_piu_email_vale_la_prima():
    esito = lettura(adulto(1, EMAIL="Anna@example.org; altra@example.org"))
    assert esito.righe[0].email == "anna@example.org"
    assert "Più di un'email: vale la prima." in messaggi(esito)
