"""Report e file per la segreteria."""

import csv
import io

import pytest
from django.urls import reverse
from openpyxl import load_workbook

from timone.core.models import Storico
from timone.eventi.models import Evento
from timone.note_spese import compilazione, export
from timone.note_spese.filtri import Filtri

from .conftest import IBAN, categoria


def _csv(cosa, utente, **filtri) -> list[dict]:
    contenuto, _ = export.crea(cosa, "csv", utente, Filtri(**filtri))
    return list(csv.DictReader(io.StringIO(contenuto.decode("utf-8-sig")), delimiter=";"))


def test_note_righe_anticipi(crea_nota, crea_anticipo, capo, porta, segreteria, nomina):
    iro = nomina("IRO", "F")
    crea_anticipo(capo, "EROGATO", firma=iro, importo=30_00)
    nota = porta(crea_nota(capo), capo, "LIQUIDATA", iro)
    (riga,) = _csv("note", segreteria)
    assert riga["Nota"] == nota.numero and riga["Stato"] == "Liquidata"
    assert (riga["Spese (centesimi)"], riga["Spese (euro)"]) == ("4000", "40,00")
    assert riga["Da pagare (centesimi)"] == "1000"
    (spesa,) = _csv("righe", segreteria)
    assert spesa["Riconosciuto (centesimi)"] == "4000" and spesa["Giustificativi"] == "1"
    (anticipo,) = _csv("anticipi", segreteria)
    assert anticipo["Nota"] == nota.numero and anticipo["Scalato (centesimi)"] == "3000"


@pytest.mark.parametrize("cosa", export.COSE)
@pytest.mark.parametrize("formato", export.FORMATI)
def test_senza_iban_ne_targhe(cosa, formato, crea_nota, crea_anticipo, viaggio, capo, segreteria):
    crea_anticipo(capo, intestatario="Intestataria Segreta")
    viaggio(crea_nota(capo), capo, "Napoli", "Roma")
    contenuto, _ = export.crea(cosa, formato, segreteria, Filtri())
    if formato == "xlsx":
        foglio = load_workbook(io.BytesIO(contenuto)).active
        testo = " ".join(str(v) for r in foglio.iter_rows(values_only=True) for v in r)
    else:
        testo = contenuto.decode("utf-8-sig")
    for vietato in (IBAN, IBAN[-4:], "Intestataria", "AA000AA"):
        assert vietato not in testo


@pytest.mark.parametrize("inizio", ["=", "+", "-", "@", "\t", "\r"])
def test_niente_formule(inizio, capo, crea_nota, segreteria):
    evento = Evento.objects.create(titolo=f"{inizio}1+1")
    nota = crea_nota(capo, evento=evento)
    compilazione.salva_spesa(
        nota,
        capo,
        categoria=categoria("vitto"),
        data=nota.righe.get().data,
        importo=1,
        descrizione='=HYPERLINK("http://example.org")',
    )
    for riga in _csv("righe", segreteria):
        assert riga["Evento"].startswith("'") and not riga["Descrizione"].startswith("=")
    foglio = load_workbook(io.BytesIO(export.crea("righe", "xlsx", segreteria, Filtri())[0])).active
    assert all(c.data_type != "f" for r in foglio.iter_rows() for c in r)


def test_importi_in_excel_mai_approssimati(crea_nota, capo, segreteria):
    crea_nota(capo, importo=12_34)
    contenuto, n = export.crea("note", "xlsx", segreteria, Filtri())
    righe = list(load_workbook(io.BytesIO(contenuto)).active.iter_rows(values_only=True))
    riga = dict(zip(*righe, strict=True))
    assert n == 1 and riga["Spese (centesimi)"] == 1234 and riga["Spese (euro)"] == 12.34


def test_stessi_filtri_dell_elenco(crea_nota, capo, crea_utente, porta, segreteria, centro):
    porta(crea_nota(capo), capo, "INVIATA")
    altro = crea_utente()
    crea_nota(altro)
    assert len(_csv("note", segreteria)) == 2
    assert len(_csv("note", segreteria, stato="INVIATA")) == 1
    assert len(_csv("righe", segreteria, cerca=altro.capo.cognome)) == 1
    assert len(_csv("note", segreteria, centro=str(centro.pk + 1))) == 0


def test_scaricare_solo_la_segreteria_e_resta_nello_storico(
    crea_nota, capo, segreteria, nomina, entra
):
    crea_nota(capo)
    url = reverse("note_spese:esporta", args=["note", "xlsx"])
    for utente in (capo, nomina("IRO", "F")):
        assert entra(utente).post(url).status_code == 403
        assert "/esporta/" not in entra(utente).get(reverse("note_spese:elenco")).content.decode()
    client = entra(segreteria)
    assert "/esporta/" in client.get(reverse("note_spese:elenco")).content.decode()
    assert client.get(url).status_code == 405
    risposta = client.post(f"{url}?cerca={capo.capo.cognome}&stato=BOZZA")
    assert risposta.status_code == 200 and "attachment" in risposta["Content-Disposition"]
    voce = Storico.objects.get(azione="note.export")
    assert voce.utente == segreteria and voce.dettagli["filtri"] == {"stato": "BOZZA"}
    assert capo.capo.cognome not in f"{voce.descrizione}{voce.dettagli}"
    sconosciuto = reverse("note_spese:esporta", args=["iban", "xlsx"])
    assert client.post(sconosciuto).status_code == 404


def test_report(crea_nota, crea_anticipo, capo, porta, nomina, segreteria, entra, anno_corrente):
    iro = nomina("IRO", "F")
    crea_anticipo(capo, "EROGATO", firma=iro)
    porta(crea_nota(capo), capo, "LIQUIDATA", iro)
    porta(crea_nota(capo), capo, "INVIATA")
    dati = export.report(anno_corrente)
    assert dati["pagato"] == 40_00 and list(dati["centri"]) == [("Centro uno", 40_00)]
    assert {n: (q, t) for n, q, t in dati["stati"]} == {
        "Liquidata": (1, 40_00),
        "Inviata": (1, 40_00),
    }
    a = dati["anticipi"]
    assert (a["versato"], a["scalato"], a["aperto"]) == (100_00, 40_00, 60_00)
    assert entra(segreteria).get(reverse("note_spese:report")).status_code == 200
    assert entra(iro).get(reverse("note_spese:report")).status_code == 403
