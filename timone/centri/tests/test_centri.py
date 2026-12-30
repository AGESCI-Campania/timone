"""Centri di costo e budget (D-24, § 8)."""

import io
import zipfile

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from openpyxl import Workbook, load_workbook

from timone.accounts.models import Ruolo
from timone.centri import budget, importazione, services
from timone.centri.models import Budget, CentroDiCosto
from timone.core import storico
from timone.core.anno import anno_scout

pytestmark = pytest.mark.django_db


@pytest.fixture
def albero():
    padre = CentroDiCosto.objects.create(codice="A", nome="Alfa")
    figlio = CentroDiCosto.objects.create(codice="A1", nome="Alfa uno", padre=padre)
    return padre, figlio


@pytest.fixture
def fonti(monkeypatch):
    """Speso e impegnato finti al posto degli altri moduli."""

    def imposta(speso: dict, impegnato: dict):
        monkeypatch.setattr(budget, "FONTI_SPESO", [lambda centri, anno: speso])
        monkeypatch.setattr(budget, "FONTI_IMPEGNATO", [lambda centri, anno: impegnato])

    return imposta


def xlsx(*righe) -> io.BytesIO:
    cartella = Workbook()
    foglio = cartella.worksheets[0]
    foglio.append(importazione.INTESTAZIONI)
    for riga in righe:
        foglio.append(riga)
    uscita = io.BytesIO()
    cartella.save(uscita)
    uscita.seek(0)
    return uscita


def test_residui_senza_somme_tra_padre_e_figli(albero, fonti):
    padre, figlio = albero
    Budget.objects.create(centro=padre, anno=2027, importo=100_00, speso_prima=10_00)
    fonti({padre.pk: 20_00, figlio.pk: 500_00}, {padre.pk: 80_00})
    conti = budget.situazioni([padre.pk, figlio.pk], 2027)
    assert (conti[padre.pk].speso, conti[padre.pk].residuo) == (30_00, 70_00)
    assert conti[padre.pk].residuo_indicativo == -10_00
    assert conti[padre.pk].a_rischio and not conti[padre.pk].sforato
    assert conti[figlio.pk].budget is None and conti[figlio.pk].residuo is None
    assert not conti[figlio.pk].sforato


def test_sforamento(albero, fonti):
    Budget.objects.create(centro=albero[0], anno=2027, importo=10_00)
    fonti({albero[0].pk: 10_01}, {})
    assert budget.situazione(albero[0].pk, 2027).sforato


def test_un_centro_non_finisce_sotto_se_stesso(albero, crea_utente):
    padre, figlio = albero
    padre.padre = figlio
    with pytest.raises(ValidationError):
        services.salva_centro(padre, crea_utente("SEGRETERIA"))


@pytest.mark.parametrize(
    ("ruolo", "gestisce", "assegna"),
    [("ADMIN", True, True), ("SEGRETERIA", True, True), ("IRO", True, False), ("RR", False, False)],
)
def test_permessi(ruolo, gestisce, assegna, albero, crea_utente, crea_capo):
    utente = crea_utente(ruolo)
    if gestisce:
        services.imposta_budget(albero[0], 2027, importo=5, speso_prima=0, utente=utente)
    else:
        with pytest.raises(PermissionDenied):
            services.imposta_budget(albero[0], 2027, importo=5, speso_prima=0, utente=utente)
    if assegna:
        services.assegna_incaricato(albero[0], crea_capo(), utente)
    else:
        with pytest.raises(PermissionDenied):
            services.assegna_incaricato(albero[0], crea_capo(), utente)


def test_l_incaricato_vede_solo_il_proprio_centro(albero, crea_utente, entra):
    padre, figlio = albero
    client = entra(crea_utente("INCARICATO_CDC", centro=figlio))
    pagina = client.get(reverse("centri:panoramica")).content.decode()
    assert "Alfa uno" in pagina and reverse("centri:dettaglio", args=[padre.pk]) not in pagina
    assert client.get(reverse("centri:dettaglio", args=[figlio.pk])).status_code == 200
    assert client.get(reverse("centri:dettaglio", args=[padre.pk])).status_code == 404
    assert client.get(reverse("centri:budget", args=[figlio.pk])).status_code == 403


def test_un_capo_qualunque_non_entra(albero, crea_utente, entra):
    assert entra(crea_utente()).get(reverse("centri:panoramica")).status_code == 403


def test_incaricato_assegnato_e_tolto_con_storico(albero, crea_utente, crea_capo):
    segreteria, capo = crea_utente("SEGRETERIA"), crea_capo()
    ruolo = services.assegna_incaricato(albero[0], capo, segreteria)
    assert list(services.incaricati(albero[0])) == [ruolo]
    with pytest.raises(ValidationError):
        services.assegna_incaricato(albero[0], capo, segreteria)
    services.togli_incaricato(ruolo, segreteria)
    assert not services.incaricati(albero[0]).exists()
    assert Ruolo.objects.filter(pk=ruolo.pk).exists()
    azioni = {v.azione for v in storico.di(albero[0])}
    assert azioni == {"centro.incaricato_assegnato", "centro.incaricato_tolto"}


def test_import_con_padre_dopo_il_figlio_e_ripetibile(crea_utente):
    utente = crea_utente("IRO")
    file = xlsx(("B1", "Beta uno", "B", 12.5, None), ("B", "Beta", None, "1.000,00", 3))
    righe = importazione.analizza(importazione.leggi(file), 2027)
    assert [r.esito for r in righe] == ["Nuovo", "Nuovo"] and not any(r.anomalie for r in righe)
    assert importazione.conferma(righe, 2027, utente) == 2
    figlio = CentroDiCosto.objects.get(codice="B1")
    assert figlio.padre.codice == "B" and figlio.budget.get().importo == 1250
    assert Budget.objects.get(centro__codice="B").speso_prima == 300
    assert importazione.conferma(righe, 2027, utente) == 0


def test_import_scambia_padre_e_figlio(albero, crea_utente):
    righe = importazione.leggi(
        xlsx(("A", "Alfa", "A1", None, None), ("A1", "Alfa uno", None, None, None))
    )
    assert importazione.conferma(righe, 2027, crea_utente("SEGRETERIA")) == 2
    assert CentroDiCosto.objects.get(codice="A").padre.codice == "A1"
    assert CentroDiCosto.objects.get(codice="A1").padre is None


def test_import_celle_vuote_non_cancellano(albero, crea_utente):
    Budget.objects.create(centro=albero[0], anno=2027, importo=700, speso_prima=5)
    righe = importazione.leggi(xlsx(("A", "Alfa nuova", None, None, None)))
    importazione.conferma(righe, 2027, crea_utente("SEGRETERIA"))
    voce = Budget.objects.get(centro=albero[0])
    assert (voce.importo, voce.speso_prima) == (700, 5)


@pytest.mark.parametrize(
    ("righe", "attesa"),
    [
        ([("X", "Ics", "X", None, None)], "sotto sé stesso"),
        ([("X", "Ics", "NIENTE", None, None)], "non esiste"),
        ([("X", "Ics", None, 1.234, None)], "non è valido"),
        ([("X", "Ics", None, -1, None)], "non è valido"),
        ([("X", "Ics", None, None, None), ("X", "Bis", None, None, None)], "più volte"),
        ([("X", None, None, None, None)], "nome manca"),
    ],
)
def test_import_anomalie(righe, attesa):
    lette = importazione.analizza(importazione.leggi(xlsx(*righe)), 2027)
    assert any(attesa in a for r in lette for a in r.anomalie)


def test_import_file_sbagliato():
    with pytest.raises(importazione.FileNonValido):
        importazione.leggi(io.BytesIO(b"non un foglio"))


def test_modello_senza_formule_e_reimportabile(crea_utente):
    CentroDiCosto.objects.create(codice="F", nome="=1+1")
    contenuto = io.BytesIO(importazione.modello(2027))
    assert load_workbook(contenuto).worksheets[0]["B2"].data_type == "s"
    contenuto.seek(0)
    [riga] = importazione.analizza(importazione.leggi(contenuto), 2027)
    assert riga.esito == "Invariato"


def test_pagine_e_import_dal_sito(albero, crea_utente, crea_capo, entra):
    client = entra(crea_utente("SEGRETERIA"))
    pk, anno = albero[0].pk, anno_scout()
    for nome, args in (
        ("panoramica", []),
        ("nuovo", []),
        ("importa", []),
        ("modello", []),
        ("dettaglio", [pk]),
        ("modifica", [pk]),
        ("budget", [pk]),
        ("incaricati", [pk]),
    ):
        assert client.get(reverse(f"centri:{nome}", args=args)).status_code == 200, nome
    risposta = client.post(reverse("centri:budget", args=[pk]), {"importo": "1.500,50"})
    assert risposta.status_code == 302
    assert Budget.objects.get(centro=pk, anno=anno).importo == 1_500_50

    capo = crea_capo(cognome="Cercabile")
    pagina = client.get(reverse("centri:incaricati", args=[pk]), {"cerca": "cercabile"})
    assert "Cercabile" in pagina.content.decode()
    client.post(reverse("centri:incaricati", args=[pk]), {"capo": capo.pk})
    [ruolo] = services.incaricati(albero[0])
    client.post(reverse("centri:togli_incaricato", args=[pk, ruolo.pk]))
    assert not services.incaricati(albero[0]).exists()

    file = SimpleUploadedFile("c.xlsx", xlsx(("Z", "Zeta", None, 9, None)).read())
    anteprima = client.post(reverse("centri:importa"), {"anno": anno, "file": file})
    assert not CentroDiCosto.objects.filter(codice="Z").exists()  # l'anteprima non scrive
    client.post(reverse("centri:importa"), {"righe": anteprima.context["firmate"]})
    assert Budget.objects.get(centro__codice="Z", anno=anno).importo == 900
    client.post(reverse("centri:importa"), {"righe": "manomesse"})


# --- Sicurezza --------------------------------------------------------------------------------


def test_lo_storico_del_centro_non_contiene_nomi(crea_utente, crea_capo, albero):
    """Lo storico resta anche dopo l'anonimizzazione del capo (A-08)."""
    segreteria, capo = crea_utente("SEGRETERIA"), crea_capo(nome="Zenobia", cognome="Inventata")
    ruolo = services.assegna_incaricato(albero[0], capo, segreteria)
    services.togli_incaricato(ruolo, segreteria)
    voci = list(storico.di(albero[0]))
    assert len(voci) == 2 and all(v.dettagli["capo"] == capo.pk for v in voci)
    for voce in voci:
        assert "Inventata" not in f"{voce.descrizione} {voce.dettagli}"
        assert "@" not in f"{voce.descrizione} {voce.dettagli}"


def test_import_rifiuta_i_file_gonfiati_o_rovinati():
    buono = xlsx(["A", "Alfa", None, None, None])
    gonfio, rovinato = io.BytesIO(), io.BytesIO()
    with (
        zipfile.ZipFile(buono) as da,
        zipfile.ZipFile(gonfio, "w", zipfile.ZIP_DEFLATED) as uno,
        zipfile.ZipFile(rovinato, "w", zipfile.ZIP_DEFLATED) as due,
    ):
        for voce in da.namelist():
            foglio = voce.endswith("sheet1.xml")
            uno.writestr(voce, da.read(voce) + (b" " * 60 * 1024 * 1024 if foglio else b""))
            due.writestr(voce, b"<worksheet><sheetData><row" if foglio else da.read(voce))
    for file in (gonfio, rovinato):
        file.seek(0)
        with pytest.raises(importazione.FileNonValido):
            importazione.leggi(file)
