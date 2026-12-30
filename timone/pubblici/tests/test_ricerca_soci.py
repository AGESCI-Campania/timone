"""Il lettore della «Ricerca Soci»: funzioni pure, dati inventati."""

import datetime

import pytest

from timone.pubblici.ricerca_soci import FileNonValido, dividi, eta, leggi, nati_entro

from .csv_finto import INTESTAZIONI, SENSIBILI, csv, persona

OGGI = datetime.date(2026, 12, 30)
GRUPPI = {"Z0001": frozenset({"ZONA PROVA", "PROVA EQUIVALENTE"})}
ZONE = {"ZONA PROVA", "PROVA EQUIVALENTE", "ZONA ALTRA"}


def leggi_file(*righe, **opzioni):
    return leggi(csv(*righe, **opzioni), oggi=OGGI, gruppi=GRUPPI, zone=ZONE)


@pytest.mark.parametrize(
    ("testo", "atteso"),
    [
        ('="a, b",01/02/2009,="",', ["a, b", "01/02/2009", "", ""]),
        ('="dice ""ciao""",x', ['dice "ciao"', "x"]),
        ('="l\'"a" b",x', ['l\'"a" b', "x"]),
        ('"a,b",c', ["a,b", "c"]),
        ("", [""]),
    ],
)
def test_campi_di_una_riga(testo, atteso):
    assert dividi(testo) == atteso


@pytest.mark.parametrize("bom", [True, False])
@pytest.mark.parametrize("fine", ["\r\n", "\n"])
def test_formato_reale(bom, fine):
    lettura = leggi_file(persona(1, NOME="Anna Maria"), bom=bom, fine=fine)
    assert (lettura.totale, lettura.anno_scout, lettura.anomalie) == (1, 2027, [])
    (giovane,) = lettura.giovani
    assert (giovane.nome, giovane.codice_socio, giovane.ordinale) == (
        "Anna Maria",
        "1000001",
        "Z0001",
    )


def test_i_dati_riservati_non_escono_dal_lettore():
    testo = repr(leggi_file(persona(1), persona(2, CONSENSO_2A="NO")))
    assert not [v for v in SENSIBILI.values() if v in testo]


@pytest.mark.parametrize(
    ("nascita", "ammesso"), [("30/12/2010", True), ("31/12/2010", False), ("29/12/2010", True)]
)
def test_sedici_anni_al_giorno_esatto(nascita, ammesso):
    lettura = leggi_file(persona(1, DATA_NASCITA=nascita))
    assert bool(lettura.giovani) == ammesso
    if not ammesso:
        assert lettura.anomalie[0].motivo == "meno di 16 anni"


def test_eta_e_29_febbraio():
    nata = datetime.date(2012, 2, 29)
    for giorno, anni in (((2028, 2, 28), 15), ((2028, 2, 29), 16), ((2027, 2, 28), 14)):
        giorno = datetime.date(*giorno)
        assert eta(nata, giorno) == anni
        assert (nata <= nati_entro(giorno)) == (anni >= 16)
    assert nati_entro(datetime.date(2028, 2, 29), 17) == datetime.date(2011, 2, 28)


@pytest.mark.parametrize(
    ("campi", "motivo"),
    [
        ({"CONSENSO_2A": "NO"}, "consenso"),
        ({"CONSENSO_2A": ""}, "consenso"),
        ({"DATA_NASCITA": ""}, "data di nascita"),
        ({"DATA_NASCITA": "31/02/2009"}, "data di nascita"),
        ({"DATA_NASCITA": "01/01/2030"}, "data di nascita"),
        ({"BRANCA": "Branca X"}, "branca"),
        ({"BRANCA": ""}, "branca"),
        ({"ZONA": "ZONA IGNOTA"}, "zona sconosciuta"),
        ({"ZONA": "ZONA ALTRA"}, "un'altra zona"),
        ({"ORDINALE": "Z9999"}, "gruppo sconosciuto"),
        ({"EMAIL": "non-valida"}, "email"),
        ({"SESSO": "X"}, "sesso"),
        ({"STATUS_SOCIO": "BOH"}, "stato"),
        ({"ANNO_SCOUT": "2026/2028"}, "anno scout"),
        ({"CODICE_SOCIO": ""}, "codice socio"),
        ({"COGNOME": ""}, "cognome"),
    ],
)
def test_anomalie_senza_dati_personali(campi, motivo):
    lettura = leggi_file(persona(1, **campi))
    assert lettura.giovani == []
    (anomalia,) = lettura.anomalie
    assert motivo in anomalia.motivo and anomalia.riga == 3
    assert "Nome1" not in repr(lettura) and "rs1@" not in repr(lettura)


def test_altre_branche_solo_contate():
    lettura = leggi_file(
        persona(1, BRANCA="Branca E/G"),
        persona(2, BRANCA="Branca L/C"),
        persona(3, BRANCA="Adulti"),
    )
    assert lettura.altre_branche == {"Branca E/G": 1, "Branca L/C": 1, "Adulti": 1}
    assert lettura.giovani == [] and lettura.anomalie == []


def test_nome_equivalente_della_zona_e_email_mancante():
    (giovane,) = leggi_file(persona(1, ZONA="Prova  equivalente", EMAIL="")).giovani
    assert giovane.email == ""


def test_codici_ripetuti():
    uguali = leggi_file(persona(1), persona(1))
    assert len(uguali.giovani) == 1 and uguali.anomalie[0].motivo == "riga ripetuta"
    diversi = leggi_file(persona(1), persona(1, EMAIL="altra@example.org"))
    assert diversi.giovani == [] and len(diversi.anomalie) == 2


def test_una_riga_rotta_non_ferma_le_altre():
    contenuto = csv(persona(1)) + b'="rotta,\r\n="a",="b"\r\n'
    lettura = leggi(contenuto, oggi=OGGI, gruppi=GRUPPI, zone=ZONE)
    assert len(lettura.giovani) == 1
    assert [a.motivo for a in lettura.anomalie] == ["numero di colonne sbagliato"] * 2


@pytest.mark.parametrize("anno", ["2027", "2026/27", "2026/2027", "2026-2027"])
def test_forme_dell_anno_scout(anno):
    assert leggi_file(persona(1, ANNO_SCOUT=anno)).anno_scout == 2027


@pytest.mark.parametrize(
    "contenuto",
    [
        b"",
        b"sep=,\r\n",
        b"\xff\xfe\x00",
        b"sep=,\r\nNOME,COGNOME\r\n",
        csv(persona(1), persona(2, ANNO_SCOUT="2026")),
        f"sep=,\r\n{','.join([*INTESTAZIONI, 'EMAIL'])}\r\n".encode(),
    ],
)
def test_file_che_non_vanno(contenuto):
    with pytest.raises(FileNonValido):
        leggi(contenuto, oggi=OGGI, gruppi=GRUPPI, zone=ZONE)


def test_piu_email_vale_la_prima():
    (giovane,) = leggi_file(persona(1, EMAIL="Rs1@example.org; altra@example.org")).giovani
    assert giovane.email == "rs1@example.org"
