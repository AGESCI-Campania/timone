"""Chi vede le note, gli IBAN e i file (§ 8, D-22, A-06)."""

import logging

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.urls import reverse

from timone.core.models import Storico
from timone.note_spese import compilazione, conservazione, iban, pdf, visibilita
from timone.note_spese.models import NotaSpese, ProfiloPagamento

from .conftest import ALTRO_IBAN, IBAN


@pytest.fixture
def note(crea_nota, capo, crea_utente, porta):
    """Una bozza e una nota inviata di `capo`, più una inviata di un'altra persona."""
    altra = crea_utente()
    return {
        "bozza": crea_nota(capo),
        "inviata": porta(crea_nota(capo), capo, "INVIATA"),
        "altrui": porta(crea_nota(altra), altra, "INVIATA"),
    }


def _viste(utente, note) -> set[str]:
    pk = set(visibilita.visibili(utente).values_list("pk", flat=True))
    return {nome for nome, nota in note.items() if nota.pk in pk}


def test_per_ruolo(note, capo, crea_utente, centro, nomina):
    tutte, inviate = {"bozza", "inviata", "altrui"}, {"inviata", "altrui"}
    assert _viste(capo, note) == {"bozza", "inviata"}
    assert _viste(crea_utente(), note) == set()
    assert _viste(crea_utente("SEGRETERIA"), note) == tutte
    assert _viste(crea_utente("ADMIN"), note) == tutte
    assert _viste(crea_utente("INCARICATO_CDC", centro=centro), note) == inviate
    responsabile = nomina("RR", "F")
    assert _viste(responsabile, note) == inviate  # tocca a loro finché mancano gli incaricati
    assert _viste(nomina("IRO", "F"), note) == inviate
    assert _viste(responsabile, note) == set()
    assert _viste(crea_utente("REDATTORE"), note) == set()


def test_incaricato_di_un_altro_centro(note, crea_utente, centro):
    altro = type(centro).objects.create(codice="C2", nome="Centro due")
    assert _viste(crea_utente("INCARICATO_CDC", centro=altro), note) == set()


def test_utente_disattivato_non_vede_nulla(note, capo):
    capo.is_active = False
    capo.save()
    assert _viste(capo, note) == set()


def test_iban_in_chiaro_solo_a_titolare_e_segreteria(note, capo, segreteria, nomina):
    nota = note["inviata"]
    assert visibilita.iban_in_chiaro(capo, nota) == IBAN
    assert visibilita.iban_in_chiaro(segreteria, nota) == IBAN
    assert visibilita.iban_in_chiaro(nomina("IRO", "F"), nota) == "IT•• •••• 3456"
    assert IBAN not in nota.iban_cifrato


def test_iban_mai_in_pagine_pdf_storico_e_log(note, capo, segreteria, nomina, entra, caplog):
    from io import BytesIO

    from pypdf import PdfReader

    caplog.set_level(logging.DEBUG)
    nota = note["inviata"]
    compilazione.imposta_iban(note["bozza"], capo, ALTRO_IBAN, "Altra Persona")
    testo = "".join(p.extract_text() for p in PdfReader(BytesIO(pdf.genera(nota))).pages)
    for utente in (capo, segreteria, nomina("IRO", "F")):
        client = entra(utente)
        for url in (
            reverse("note_spese:elenco"),
            reverse("note_spese:dettaglio", args=[nota.pk]),
        ):
            testo += client.get(url).content.decode()
    testo += str(list(Storico.objects.values_list("descrizione", "dettagli")))
    testo += caplog.text
    for valore in (IBAN, ALTRO_IBAN):
        assert valore not in testo.replace(" ", "")


def test_con_un_altra_chiave_l_iban_si_puo_riscrivere(note, capo, settings):
    settings.TIMONE_CHIAVE_CIFRATURA = "altra"
    nota = NotaSpese.objects.get(pk=note["bozza"].pk)
    assert nota.iban_mascherato == "non leggibile"
    nota = compilazione.imposta_iban(nota, capo, IBAN, "X")
    assert visibilita.iban_in_chiaro(capo, nota) == IBAN


def test_chi_cambia_l_iban(note, capo, segreteria, crea_utente):
    with pytest.raises(PermissionDenied):
        compilazione.imposta_iban(note["bozza"], segreteria, ALTRO_IBAN, "X")
    with pytest.raises(ValidationError):
        compilazione.imposta_iban(note["inviata"], segreteria, ALTRO_IBAN, "X")
    with pytest.raises(PermissionDenied):
        compilazione.salva_profilo(crea_utente(), IBAN, "X", di={"capo_id": capo.capo_id})


def test_il_profilo_si_ritrova_nelle_note_nuove(crea_nota, capo, evento):
    compilazione.salva_profilo(capo, IBAN, "Nome Cognome", di={"capo_id": capo.capo_id})
    nota = compilazione.crea_nota(capo, evento=evento, incarico="Staff")
    assert (nota.iban_mascherato, nota.intestatario) == ("IT•• •••• 3456", "Nome Cognome")
    conservazione.dimentica_capo(capo.capo_id)
    assert not ProfiloPagamento.objects.exists()


@pytest.mark.parametrize(
    "valore", ["", "IT60X0542811101000000123457", "IT60", "ZZ001234", IBAN[:-1]]
)
def test_iban_non_valido_senza_ripeterlo(valore):
    with pytest.raises(ValidationError) as errore:
        iban.normalizza(valore)
    assert not valore or valore not in str(errore.value)


def test_iban_con_spazi():
    assert iban.normalizza("it60 x054 2811 1010 0000 0123 456") == IBAN


def test_file_solo_a_chi_vede_la_nota(note, capo, crea_utente, entra, settings):
    nota = note["bozza"]
    url = reverse("note_spese:allegato", args=[nota.pk, nota.allegati.get().pk])
    assert entra(crea_utente()).get(url).status_code == 404
    risposta = entra(capo).get(url)
    assert risposta.status_code == 200 and b"".join(risposta.streaming_content)[:5] == b"%PDF-"
    settings.DIETRO_PROXY = True
    risposta = entra(capo).get(url)
    assert risposta["X-Accel-Redirect"] == "/protetti/" + nota.allegati.get().file.name
    assert risposta.content == b"" and risposta["Cache-Control"] == "private, no-store"
    altra = note["inviata"]  # il file si cerca dentro la nota indicata
    url = reverse("note_spese:allegato", args=[altra.pk, nota.allegati.get().pk])
    assert entra(capo).get(url).status_code == 404
