"""Riquadri con i numeri nelle pagine degli accessi."""

import html
import re

import pytest
from django.urls import reverse

from timone.accounts.models import InvitoSestante, RichiestaAccesso

pytestmark = pytest.mark.django_db


def riquadri(testo: str) -> dict[str, str]:
    """I riquadri con un numero: etichetta -> numero."""
    trovati = re.findall(
        r'timone-numero__valore">([^<]*)</strong>\s*<span class="timone-numero__etichetta">'
        r'(?:<span class="visually-hidden">Urgente: </span>)?([^<]*)</span>',
        testo,
    )
    return {html.unescape(etichetta): valore for valore, etichetta in trovati}


def pagina(client, url: str) -> str:
    risposta = client.get(url)
    assert risposta.status_code == 200
    testo = risposta.content.decode()
    assert testo.count("<h1") == 1
    assert not re.search(r"\sstyle=|\son\w+=|<style", testo)
    return testo


def test_numeri_di_utenti_e_ruoli(crea_utente, entra):
    segreteria = crea_utente("SEGRETERIA")
    InvitoSestante.objects.create(utente=crea_utente(), stato=InvitoSestante.Stato.ERRORE)
    RichiestaAccesso.objects.create(tipo=RichiestaAccesso.Tipo.ACCESSO)
    client = entra(segreteria)
    # Con una ricerca i riquadri restano sul totale
    testo = pagina(client, reverse("accounts:utenti") + "?q=nessunocosi")
    assert riquadri(testo) == {
        "Richiesta di accesso da controllare": "1",
        "Invito non partito o scaduto": "1",
        "Persona con un ruolo": "1",
    }
    for indirizzo in ("?mostra=inviti", "?mostra=ruoli"):
        assert reverse("accounts:utenti") + indirizzo in testo
    assert f'href="{reverse("accounts:richieste")}"' in testo
    assert "timone-vuoto" in testo


def test_elenco_delle_richieste_vuoto(crea_utente, entra):
    testo = pagina(entra(crea_utente("SEGRETERIA")), reverse("accounts:richieste"))
    assert "Nessuna richiesta in attesa." in testo and "timone-vuoto" in testo


@pytest.mark.parametrize("ruoli", [(), ("IRO",), ("RR",), ("REDAZIONE_NEWSLETTER",)])
def test_i_numeri_non_li_vede_chi_non_gestisce_gli_accessi(crea_utente, entra, ruoli):
    assert entra(crea_utente(*ruoli)).get(reverse("accounts:utenti")).status_code == 403
