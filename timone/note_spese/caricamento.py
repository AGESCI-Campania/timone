"""Dati iniziali del modulo: ripetibili, non toccano ciò che è già stato cambiato dal sito."""

import csv
import datetime
import re
import unicodedata
from pathlib import Path

from .models import CategoriaSpesa, Localita, TariffaChilometrica

COMUNI = Path(__file__).parent / "dati" / "comuni_italiani.csv"
Calcolo = CategoriaSpesa.Calcolo

# (codice, nome, calcolo, giustificativo, tratta, descrizione), dalle voci dell'Allegato A
CATEGORIE = {
    ("viaggio", "Viaggio"): (
        (
            "auto-andata-ritorno",
            "Auto, andata e ritorno",
            Calcolo.ANDATA_RITORNO,
            False,
            True,
            False,
        ),
        ("auto-altro", "Auto, altri spostamenti", Calcolo.ALTRO_SPOSTAMENTO, False, True, False),
        ("treno-nave", "Treno o nave", Calcolo.DOCUMENTO, True, True, False),
        ("aereo", "Aereo", Calcolo.DOCUMENTO, True, True, False),
        ("bus-metro-taxi", "Bus, metro o taxi", Calcolo.DOCUMENTO, True, True, False),
        ("parcheggio", "Parcheggio", Calcolo.DOCUMENTO, True, False, False),
    ),
    ("logistica", "Logistica"): (
        ("alloggio", "Alloggio", Calcolo.DOCUMENTO, True, False, True),
        ("vitto", "Vitto", Calcolo.DOCUMENTO, True, False, True),
    ),
    ("altre-spese", "Altre spese"): (
        ("cancelleria", "Cancelleria", Calcolo.DOCUMENTO, True, False, True),
        ("materiale", "Materiale", Calcolo.DOCUMENTO, True, False, True),
        ("varie", "Varie", Calcolo.DOCUMENTO, True, False, True),
    ),
}

# Valide dal 12/10/2026 (D-20). Prima di quella data non c'è una tariffa: non si calcola (V-08)
TARIFFE_DAL = datetime.date(2026, 10, 12)
TARIFFE = {
    TariffaChilometrica.Fascia.TRE_O_PIU: 40,
    TariffaChilometrica.Fascia.BREVE: 30,
    TariffaChilometrica.Fascia.LUNGA: 25,
}


def normalizza(nome: str) -> str:
    """Per la ricerca: minuscolo, senza accenti, apostrofi e segni."""
    piano = unicodedata.normalize("NFKD", nome).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", piano).strip()


def categorie() -> None:
    ordine = 0
    for (codice_padre, nome_padre), figlie in CATEGORIE.items():
        ordine += 10
        padre, _ = CategoriaSpesa.objects.get_or_create(
            codice=codice_padre,
            defaults={"nome": nome_padre, "ordine": ordine, "richiede_giustificativo": False},
        )
        for codice, nome, calcolo, giustificativo, tratta, descrizione in figlie:
            ordine += 10
            CategoriaSpesa.objects.get_or_create(
                codice=codice,
                defaults={
                    "nome": nome,
                    "padre": padre,
                    "calcolo": calcolo,
                    "richiede_giustificativo": giustificativo,
                    "richiede_tratta": tratta,
                    "richiede_descrizione": descrizione,
                    "ordine": ordine,
                },
            )


def tariffe() -> None:
    for fascia, centesimi in TARIFFE.items():
        if not TariffaChilometrica.objects.filter(fascia=fascia).exists():
            TariffaChilometrica.objects.create(
                fascia=fascia, centesimi_km=centesimi, dal=TARIFFE_DAL
            )


def comuni() -> None:
    presenti = set(
        Localita.objects.filter(codice_istat__isnull=False).values_list("codice_istat", flat=True)
    )
    with COMUNI.open(encoding="utf-8", newline="") as file:
        nuovi = [
            Localita(
                nome=r["nome"],
                nome_ricerca=normalizza(r["nome"]),
                sigla=r["sigla_provincia"],
                codice_istat=r["codice_istat"],
                latitudine=r["latitudine"],
                longitudine=r["longitudine"],
            )
            for r in csv.DictReader(file)
            if r["codice_istat"] not in presenti
        ]
    Localita.objects.bulk_create(nuovi, batch_size=1000)


def note_spese() -> None:
    categorie()
    tariffe()
    comuni()
