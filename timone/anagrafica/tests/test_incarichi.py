"""Incarichi regionali: posti, date, tipi (D-12)."""

import datetime

import pytest

from timone.anagrafica import incarichi as inc
from timone.anagrafica.models import Incarico, TipoIncarico
from timone.core import storico

OGGI = datetime.date.today()
IERI, DOMANI = OGGI - datetime.timedelta(days=1), OGGI + datetime.timedelta(days=1)


@pytest.fixture(autouse=True)
def tipi(db):
    inc.carica_tipi_iniziali()


@pytest.fixture
def iro():
    return TipoIncarico.objects.get(codice=TipoIncarico.IRO)


def tipo(codice):
    return TipoIncarico.objects.get(codice=codice)


def posti_vacanti(codice):
    return next(
        [p.sesso for p in q.posti if p.vacante] for q in inc.quadro() if q.tipo.codice == codice
    )


def test_caricamento_ripetibile_che_rispetta_le_modifiche(iro):
    assert TipoIncarico.objects.count() == len(inc.TIPI_INIZIALI)
    assert {t.codice for t in TipoIncarico.objects.filter(di_sistema=True, posti="DIARCHIA")} == {
        "RR",
        "IRO",
        "METODO",
        "FOCA",
        "BRANCA_LC",
        "BRANCA_EG",
        "BRANCA_RS",
    }
    comunicazione = tipo("COMUNICAZIONE")
    comunicazione.nome, comunicazione.posti = "Ufficio stampa", "DIARCHIA"
    inc.salva_tipo(comunicazione, None)
    inc.carica_tipi_iniziali()
    comunicazione.refresh_from_db()
    assert (comunicazione.nome, comunicazione.posti) == ("Ufficio stampa", "DIARCHIA")
    assert TipoIncarico.objects.count() == len(inc.TIPI_INIZIALI)


def test_un_posto_maschile_e_uno_femminile(iro, crea_capo):
    assert posti_vacanti("IRO") == ["F", "M"]
    lei, lui, altra = crea_capo(sesso="F"), crea_capo(sesso="M"), crea_capo(sesso="F")
    inc.assegna(iro, lei, OGGI, None, None)
    assert posti_vacanti("IRO") == ["M"]
    with pytest.raises(inc.IncaricoNonValido, match="posto femminile è occupato"):
        inc.assegna(iro, altra, DOMANI, None, None)
    inc.assegna(iro, lui, OGGI, None, None)
    assert posti_vacanti("IRO") == []
    assert set(inc.incarichi_attivi().values_list("capo", flat=True)) == {lei.pk, lui.pk}


def test_settore_con_una_persona_o_due(crea_capo):
    settore = tipo("GPN")
    lei, lui = crea_capo(sesso="F"), crea_capo(sesso="M")
    inc.assegna(settore, lei, OGGI, None, None)
    assert posti_vacanti("GPN") == []  # con una persona sola l'altro posto non è vacante
    with pytest.raises(inc.IncaricoNonValido, match="occupato"):
        inc.assegna(settore, lui, OGGI, None, None)
    settore.posti = "DIARCHIA"
    inc.salva_tipo(settore, None)
    assert posti_vacanti("GPN") == ["M"]
    inc.assegna(settore, lui, OGGI, None, None)
    settore.posti = "SINGOLO"
    with pytest.raises(inc.IncaricoNonValido, match="non sono validi"):
        inc.salva_tipo(settore, None)


def test_senza_limiti_ma_non_due_volte_la_stessa_persona(crea_capo):
    pattuglia, uno, due = tipo("PATTUGLIA"), crea_capo(), crea_capo()
    for capo in (uno, due):
        inc.assegna(pattuglia, capo, OGGI, None, None)
    with pytest.raises(inc.IncaricoNonValido, match="ha già questo incarico"):
        inc.assegna(pattuglia, uno, DOMANI, None, None)
    assert next(q for q in inc.quadro() if q.tipo == pattuglia).vacanti == 0


def test_successione_e_prolungamento(iro, crea_capo):
    prima, dopo = crea_capo(), crea_capo()
    vecchio = inc.assegna(iro, prima, IERI, OGGI, None)
    inc.assegna(iro, dopo, DOMANI, None, None)
    assert inc.incarichi_attivi(prima).exists() and not inc.incarichi_attivi(dopo).exists()
    assert inc.incarichi_attivi(dopo, DOMANI).exists()
    with pytest.raises(inc.IncaricoNonValido, match="occupato"):
        inc.cambia_fine(vecchio, DOMANI, None)
    with pytest.raises(inc.IncaricoNonValido, match="prima dell'inizio"):
        inc.cambia_fine(vecchio, IERI - datetime.timedelta(days=1), None)


def test_chiusura_vacanza_e_storico(iro, crea_capo, crea_utente):
    segretaria, capo = crea_utente("SEGRETERIA"), crea_capo()
    incarico = inc.assegna(iro, capo, IERI, None, segretaria)
    inc.cambia_fine(incarico, IERI, segretaria)
    assert posti_vacanti("IRO") == ["F", "M"] and Incarico.objects.filter(pk=incarico.pk).exists()
    voci = storico.di(capo)
    assert [v.azione for v in voci] == ["incarico.fine_cambiata", "incarico.assegnato"]
    assert {v.utente for v in voci} == {segretaria}


def test_solo_capi_attivi(iro, crea_capo):
    with pytest.raises(inc.IncaricoNonValido, match="capi attivi"):
        inc.assegna(iro, crea_capo(attivo=False), OGGI, None, None)
    capo = crea_capo()
    incarico = inc.assegna(iro, capo, OGGI, OGGI, None)
    capo.attivo = False
    capo.save()
    with pytest.raises(inc.IncaricoNonValido, match="non è più attivo"):
        inc.cambia_fine(incarico, DOMANI, None)


def test_si_elimina_solo_un_incarico_futuro(iro, crea_capo, crea_utente):
    capo = crea_capo()
    futuro = inc.assegna(iro, capo, DOMANI, None, None)
    ruolo = crea_utente("IRO").ruoli.get()
    ruolo.incarico = futuro
    ruolo.save()
    with pytest.raises(inc.IncaricoNonValido, match="ha già dato un ruolo"):
        inc.elimina_futuro(futuro, None)
    ruolo.delete()
    inc.elimina_futuro(futuro, None)
    in_corso = inc.assegna(iro, capo, OGGI, None, None)
    with pytest.raises(inc.IncaricoNonValido, match="già iniziato"):
        inc.elimina_futuro(in_corso, None)


def test_tipi_di_sistema_e_tipi_in_uso(iro, crea_capo):
    iro.nome, iro.codice = "Organizzazione", "ALTRO"
    inc.salva_tipo(iro, None)
    iro.refresh_from_db()
    assert (iro.nome, iro.codice) == ("Organizzazione", "IRO")
    iro.posti = "LIBERO"
    with pytest.raises(inc.IncaricoNonValido):
        inc.salva_tipo(iro, None)
    pattuglia = tipo("PATTUGLIA")
    inc.assegna(pattuglia, crea_capo(), OGGI, None, None)
    pattuglia.attivo = False
    with pytest.raises(inc.IncaricoNonValido, match="chiudili prima"):
        inc.salva_tipo(pattuglia, None)


def test_dopo_incarico_nella_stessa_transazione(iro, crea_capo, monkeypatch):
    chiamati = []
    monkeypatch.setattr(inc, "DOPO_INCARICO", [chiamati.append])
    capo = crea_capo()
    incarico = inc.assegna(iro, capo, OGGI, None, None)
    inc.cambia_fine(incarico, DOMANI, None)
    inc.cambia_fine(incarico, DOMANI, None)  # nessuna modifica
    assert chiamati == [capo, capo]

    def rotta(_):
        raise RuntimeError

    monkeypatch.setattr(inc, "DOPO_INCARICO", [rotta])
    with pytest.raises(RuntimeError):
        inc.cambia_fine(incarico, None, None)
    incarico.refresh_from_db()
    assert incarico.al == DOMANI
