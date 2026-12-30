"""Anonimizzazione di un capo (A-08)."""

import datetime

import pytest

from timone.anagrafica import anonimizzazione as anon
from timone.anagrafica import doppioni, incarichi
from timone.anagrafica.models import Capo, Censimento, TipoIncarico
from timone.core import storico
from timone.core.anno import anno_scout

DATI = {
    "nome": "Anna",
    "cognome": "Verdi",
    "email": "anna@example.org",
    "cellulare": "3330000001",
    "codice_fiscale": "VRDNNA80C45F839X",
    "data_nascita": datetime.date(1980, 3, 5),
}


@pytest.fixture
def capo(crea_capo):
    return crea_capo(attivo=False, **DATI)


def test_toglie_i_dati_e_lascia_le_relazioni(capo, crea_capo):
    ieri = datetime.date.today() - datetime.timedelta(days=1)
    tipo = TipoIncarico.objects.create(codice="t", nome="T", posti="LIBERO")
    incarico = capo.incarichi.create(tipo=tipo, dal=ieri, al=ieri)
    codice = capo.codice_socio
    assert anon.anonimizza(capo)
    capo = Capo.objects.get(pk=capo.pk)
    assert capo.anonimizzato_il and str(capo) == "Capo anonimo" and capo.incarichi.get() == incarico
    valori = " ".join(str(v) for v in Capo.objects.filter(pk=capo.pk).values()[0].values())
    for dato in (*map(str, DATI.values()), codice):
        assert dato not in valori
        for voce in storico.di(capo):
            assert dato not in f"{voce.descrizione} {voce.dettagli}"
    assert capo.codice_socio != codice and capo.censimento is None
    assert not Censimento.objects.filter(codice__capo=capo).exists()
    assert not Capo.objects.attivi().filter(pk=capo.pk).exists()
    assert not anon.anonimizza(capo)  # già fatto


def test_non_tocca_chi_e_attivo_o_ha_incarichi(crea_capo, capo):
    assert not anon.anonimizza(crea_capo())
    tipo = TipoIncarico.objects.create(codice="t", nome="T", posti="LIBERO")
    capo.incarichi.create(tipo=tipo, dal=datetime.date(2020, 1, 1))
    assert incarichi.incarichi_attivi(capo).exists() and not anon.anonimizza(capo)


def test_trattenuto_dai_documenti_contabili(capo, monkeypatch):
    monkeypatch.setattr(anon, "TRATTIENI", [lambda c: False, lambda c: c.pk == capo.pk])
    assert not anon.anonimizza(capo)
    capo.refresh_from_db()
    assert capo.nome == "Anna"


def test_gli_altri_moduli_tolgono_i_loro_dati(capo, monkeypatch):
    chiamati = []
    monkeypatch.setattr(anon, "ANONIMIZZA_ANCHE", [chiamati.append])
    anon.anonimizza(capo)
    assert chiamati == [capo]


def test_anche_la_riga_del_codice_collegato(capo, crea_capo):
    altro = crea_capo(attivo=False, anno=anno_scout() - 1, **DATI)
    doppioni.cerca_doppioni()
    resta = doppioni.collega(doppioni.da_controllare().get().pk, None)
    assert resta == capo
    assert not anon.anonimizza(altro)  # si passa dalla persona rimasta
    assert anon.anonimizza(resta)
    altro.refresh_from_db()
    assert altro.anonimizzato_il and not altro.email and altro.nome != "Anna"
