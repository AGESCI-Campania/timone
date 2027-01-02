"""Pagine aperte dopo un aggiornamento e messaggi «Da sapere» (D-80, issue 24)."""

import re
from datetime import date, datetime, timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from timone.accounts.permessi import e_segreteria
from timone.core import aggiornamenti, da_sapere
from timone.core.da_sapere import Messaggio
from timone.core.models import MessaggioLetto

VERSIONE = "/versione/"
IERI = timezone.localdate() - timedelta(days=1)


def _messaggio(codice="prova", dal=None, per=e_segreteria, **campi):
    return Messaggio(codice, dal or timezone.localdate(), "Novità di prova", "Testo.", per, **campi)


@pytest.fixture
def messaggi(monkeypatch):
    def scegli(*elenco):
        monkeypatch.setattr(da_sapere, "MESSAGGI", elenco)

    return scegli


def _home(client):
    return client.get(reverse("home")).content.decode()


def test_la_pagina_e_il_server_dicono_la_stessa_versione(crea_utente, entra):
    client = entra(crea_utente())
    risposta = client.get(VERSIONE)
    assert risposta.json() == {"versione": aggiornamenti.versione_installata()}
    assert "no-store" in risposta["Cache-Control"]
    avviso = re.search(r'<div[^>]*id="versione-nuova"[^>]*>', _home(client))
    assert avviso and f'data-versione="{aggiornamenti.versione_installata()}"' in avviso[0]
    assert "hidden" in avviso[0] and "data-da-invio" not in avviso[0]


def test_senza_accesso_la_versione_non_si_dice(client, db):
    risposta = client.get(VERSIONE)
    assert risposta.status_code == 403 and risposta.json() == {}
    html = _home(client)
    assert "versione-nuova" not in html and "versione-server" not in html


def test_le_versioni_nel_pie_di_pagina(crea_utente, entra):
    """Issue 31."""
    versione = aggiornamenti.versione_installata()
    piede = _home(entra(crea_utente())).split("<footer", 1)[1]
    assert f"App v{versione}<" in piede
    assert f"Server v{versione}<" in piede and 'id="versione-server"' in piede


def test_il_risultato_di_un_invio_non_si_ricarica_da_solo(crea_utente, entra):
    """Un modulo con un errore torna come risposta a un invio: ricaricarlo lo ripeterebbe."""
    risposta = entra(crea_utente()).post(
        reverse("accounts:profilo"), {"azione": "email", "email": "non valida"}
    )
    assert risposta.status_code == 200 and "data-da-invio" in risposta.content.decode()


def test_da_sapere_solo_ai_destinatari_e_una_volta(crea_utente, entra, messaggi):
    messaggi(_messaggio(url_name="core:impostazioni", collegamento="Apri"))
    assert "Novità di prova" not in _home(entra(crea_utente()))
    client = entra(crea_utente("SEGRETERIA"))
    html = _home(client)
    assert "Novità di prova" in html and "Ho capito" in html
    assert "installa-app" not in html  # un riquadro alla volta
    url = reverse("core:ho_capito", args=["prova"])
    assert client.get(url).status_code == 405
    assert client.post(url).url == reverse("home")
    client.post(url)  # due volte non è un errore
    assert MessaggioLetto.objects.count() == 1
    html = _home(client)
    assert "Novità di prova" not in html and "installa-app" in html


def test_chi_arriva_dopo_non_vede_i_messaggi_vecchi(crea_utente, messaggi):
    messaggi(_messaggio("nuovo"), _messaggio("vecchio", IERI))
    utente = crea_utente("ADMIN")
    assert [m.codice for m in da_sapere.per(utente)] == ["nuovo"]
    utente.date_joined = timezone.now() - timedelta(days=5)
    assert [m.codice for m in da_sapere.per(utente)] == ["vecchio", "nuovo"]


def test_non_si_segna_un_messaggio_di_altri_o_inventato(crea_utente, messaggi):
    messaggi(_messaggio())
    assert not da_sapere.segna_letto(crea_utente(), "prova")
    assert not da_sapere.segna_letto(crea_utente("SEGRETERIA"), "inventato")
    assert not MessaggioLetto.objects.exists()


def test_al_posto_di_un_altro_non_si_preme_ho_capito(crea_utente, entra, messaggi):
    messaggi(_messaggio())
    altro = crea_utente("SEGRETERIA")
    client = entra(crea_utente("ADMIN"))
    client.post(reverse("accounts:impersona"), {"user_pk": altro.pk})
    html = _home(client)
    assert "Novità di prova" in html and "Ho capito" not in html
    client.post(reverse("core:ho_capito", args=["prova"]))
    assert not MessaggioLetto.objects.exists()


def test_i_messaggi_scritti_sono_a_posto():
    codici = [m.codice for m in da_sapere.MESSAGGI]
    assert len(codici) == len(set(codici))
    for m in da_sapere.MESSAGGI:
        assert isinstance(m.dal, date) and not isinstance(m.dal, datetime)
        assert re.fullmatch(r"[a-z0-9-]{1,60}", m.codice)
        assert bool(m.url_name) == bool(m.collegamento)
        if m.url_name:
            reverse(m.url_name)
