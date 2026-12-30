"""Budget, conservazione, segnalazioni, PDF, dati iniziali, confini del modulo."""

import ast
import datetime
import io
from pathlib import Path

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.utils import timezone
from pypdf import PdfReader

from timone.centri.budget import situazione
from timone.centri.models import Budget
from timone.eventi.models import Evento
from timone.note_spese import caricamento, compilazione, conti, pdf, transizioni
from timone.note_spese.interfacce import piattaforma
from timone.note_spese.models import CategoriaSpesa, Localita, NotaSpese, TariffaChilometrica
from timone.note_spese.segnalazioni import segnalazioni

from .conftest import categoria, file, immagine, pdf_vuoto


def _testo(contenuto: bytes) -> str:
    return "".join(p.extract_text() for p in PdfReader(io.BytesIO(contenuto)).pages)


# --- Budget


def test_impegnato_poi_speso(crea_nota, capo, porta, nomina, centro, evento, anno_corrente):
    Budget.objects.create(centro=centro, anno=anno_corrente, importo=70_00)
    iro = nomina("IRO", "F")
    porta(crea_nota(capo), capo, "IN_VERIFICA")  # non conta
    porta(crea_nota(capo), capo, "AUTORIZZATA", iro)
    conto = situazione(centro.pk, anno_corrente)
    assert (conto.speso, conto.impegnato, conto.residuo) == (0, 40_00, 70_00)
    pagata = porta(crea_nota(capo), capo, "LIQUIDATA", iro)
    conto = situazione(centro.pk, anno_corrente)
    assert (conto.speso, conto.impegnato, conto.residuo_indicativo) == (40_00, 40_00, -10_00)
    assert conti.totale_liquidato_evento(evento) == pagata.totale == 40_00


def test_il_budget_si_consuma_nell_anno_del_pagamento(
    crea_nota, capo, porta, nomina, centro, segreteria, e_il
):
    e_il(2027, 9, 28)
    nota = porta(crea_nota(capo), capo, "AUTORIZZATA", nomina("IRO", "F"))
    assert situazione(centro.pk, 2027).impegnato == 40_00
    e_il(2027, 10, 3)
    transizioni.liquida(nota, segreteria, data=datetime.date(2027, 10, 2), riferimento="x")
    assert (situazione(centro.pk, 2027).impegnato, situazione(centro.pk, 2027).speso) == (0, 0)
    assert situazione(centro.pk, 2028).speso == 40_00


def test_capo_trattenuto_per_dieci_anni(crea_nota, capo, porta, crea_utente, e_il):
    solo_bozza = crea_utente()
    e_il(2027, 1, 10)
    crea_nota(solo_bozza)
    porta(crea_nota(capo), capo, "INVIATA")
    assert not conti.capo_trattenuto(solo_bozza.capo)
    assert conti.capo_trattenuto(capo.capo, datetime.date(2037, 9, 30))
    assert list(conti.capi_trattenuti(datetime.date(2037, 9, 30))) == [capo.capo_id]
    assert not conti.capo_trattenuto(capo.capo, datetime.date(2037, 10, 1))


# --- Segnalazioni


def test_passeggero_che_chiede_la_stessa_tratta(crea_nota, capo, crea_utente, porta, viaggio):
    altra = crea_utente()
    sua = crea_nota(altra)
    viaggio(sua, altra, "Napoli", "Roma", targa="CC333CC")
    porta(sua, altra, "INVIATA")
    nota = crea_nota(capo)
    passeggera = piattaforma().persona(f"capo-{altra.capo_id}")
    viaggio(nota, capo, "Napoli", "Roma", passeggeri=[passeggera])
    assert any("stessa tratta" in s for s in segnalazioni(nota))
    transizioni.annulla(sua, altra)
    assert not any("stessa tratta" in s for s in segnalazioni(nota))


@pytest.mark.parametrize(("giorno_altra", "attesa"), [(2, True), (4, False)])
def test_stessa_targa_negli_stessi_giorni(
    giorno_altra, attesa, crea_nota, capo, crea_utente, porta, viaggio
):
    """L'auto è occupata dall'andata al ritorno."""
    oggi = timezone.localdate()

    def fa(giorni):
        return oggi - datetime.timedelta(days=giorni)

    altra = crea_utente()
    sua = crea_nota(altra)
    viaggio(sua, altra, "Bari", "Lecce", voce="auto-altro", data=fa(giorno_altra))
    porta(sua, altra, "INVIATA")
    nota = crea_nota(capo)
    viaggio(nota, capo, "Napoli", "Roma", data=fa(3))
    viaggio(nota, capo, "Roma", "Napoli", data=fa(1))
    assert any("targa" in s for s in segnalazioni(nota)) is attesa


def test_intestatario_originali_e_sforamento(
    crea_nota, capo, porta, centro, anno_corrente, segreteria
):
    Budget.objects.create(centro=centro, anno=anno_corrente, importo=39_99)
    nota = crea_nota(capo)
    rovesciato = " ".join(reversed(str(capo.capo).upper().split()))
    nota = compilazione.imposta_iban(nota, capo, "DE89370400440532013000", rovesciato)
    assert not nota.intestatario_diverso
    nota = compilazione.imposta_iban(nota, capo, "DE89370400440532013000", "Altra Persona")
    nota = porta(nota, capo, "INVIATA")
    testi = " ".join(segnalazioni(nota))
    assert "Altra Persona" in testi and "originali" in testi and "supera il budget" in testi
    nota = transizioni.segna_originali(nota, segreteria, True)
    assert "originali" not in " ".join(segnalazioni(nota))


# --- PDF


def test_pdf_con_giustificativi_in_coda(crea_nota, capo, porta, nomina):
    nota = crea_nota(capo)
    riga = nota.righe.get()
    compilazione.carica(nota, capo, file(immagine("PNG"), "foto.png"), [riga])
    compilazione.carica(nota, capo, file(pdf_vuoto(3)), [riga])
    nota = porta(nota, capo, "LIQUIDATA", nomina("IRO", "F"))
    contenuto = pdf.genera(nota)
    # nota, copertina + 1 pagina, foto, copertina + 3 pagine
    assert len(PdfReader(io.BytesIO(contenuto)).pages) == 1 + 2 + 1 + 4
    testo = _testo(contenuto)
    for atteso in (nota.numero, "40,00 €", "Totale da rimborsare", "CRO 123", "80094100635"):
        assert atteso in testo
    assert pdf.nome_file(nota) == f"nota-spese-{nota.numero.replace('/', '-')}.pdf"


def test_pdf_con_un_file_sparito_o_rovinato(crea_nota, capo):
    nota = crea_nota(capo)
    allegato = nota.allegati.get()
    allegato.file.storage.delete(allegato.file.name)
    assert "non è leggibile" in _testo(pdf.genera(nota))


def test_pdf_non_interpreta_il_testo_del_capo(crea_nota, capo):
    nota = crea_nota(capo)
    compilazione.salva_spesa(
        nota,
        capo,
        categoria=categoria("varie"),
        data=timezone.localdate(),
        importo=1,
        descrizione='<img src="file:///etc/passwd">',
    )
    assert "<img" in _testo(pdf.genera(nota))


# --- Dati iniziali


def test_caricamento_ripetibile_senza_toccare_le_modifiche():
    caricamento.note_spese()
    assert Localita.objects.count() == 7893
    CategoriaSpesa.objects.filter(codice="vitto").update(nome="Pasti")
    TariffaChilometrica.objects.filter(fascia="BREVE").update(centesimi_km=31)
    quante = CategoriaSpesa.objects.count()
    caricamento.note_spese()
    assert (Localita.objects.count(), CategoriaSpesa.objects.count()) == (7893, quante)
    assert CategoriaSpesa.objects.get(codice="vitto").nome == "Pasti"
    assert TariffaChilometrica.objects.get(fascia="BREVE").centesimi_km == 31


# --- Persone ed eventi


def test_nota_per_un_beneficiario_esterno(crea_nota, segreteria, capo, porta):
    persona = piattaforma().crea_esterno({"nome": "Persona", "cognome": "Esterna"}, segreteria)
    nota = porta(crea_nota(segreteria, persona=persona), segreteria, "INVIATA")
    assert nota.per_conto and nota.beneficiario == str(nota.esterno)
    with pytest.raises(PermissionDenied):
        crea_nota(capo, persona=persona)


def test_unire_un_evento_sposta_le_note(crea_nota, capo, segreteria, evento):
    doppione = piattaforma().crea_evento({"titolo": "Campo prova"}, capo)
    assert not doppione.convalidato
    nota = crea_nota(capo, evento=doppione)
    assert transizioni.unisci_eventi(doppione, evento, segreteria) == 1
    assert NotaSpese.objects.get(pk=nota.pk).evento == evento
    assert doppione not in piattaforma().eventi()
    with pytest.raises(ValidationError, match="unire"):  # un evento convalidato non si unisce
        transizioni.unisci_eventi(evento, Evento.objects.create(titolo="Altro"), segreteria)


# --- D-03


def test_solo_la_piattaforma_importa_le_altre_app():
    cartella = Path(caricamento.__file__).parent
    ammessi = ("timone.core", "timone.note_spese")
    for percorso in cartella.glob("*.py"):
        if percorso.name in ("piattaforma_timone.py", "apps.py"):
            continue
        for nodo in ast.walk(ast.parse(percorso.read_text())):
            moduli = []
            if isinstance(nodo, ast.Import):
                moduli = [a.name for a in nodo.names]
            elif isinstance(nodo, ast.ImportFrom) and nodo.level == 0:
                moduli = [nodo.module or ""]
            for modulo in moduli:
                assert not modulo.startswith("timone") or modulo.startswith(ammessi), (
                    percorso.name,
                    modulo,
                )
