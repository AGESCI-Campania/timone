"""Riquadri con i numeri nell'elenco dei pubblici."""

import html
import re

import pytest
from django.urls import reverse

from timone.pubblici.models import Pubblico

from .test_pubblici import corrente, importa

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


def test_numeri_per_ruolo(crea_capo, crea_utente, entra):
    segretaria = crea_utente("SEGRETERIA")
    crea_capo()  # zona e gruppo dell'import
    importa(segretaria, corrente(1), corrente(2))
    Pubblico.objects.create(nome="Capi tutti")
    url = reverse("pubblici:elenco")
    testo = pagina(entra(segretaria), url)
    assert riquadri(testo) == {
        "Pubblico": "1",
        "Pubblici in uso": "0",
        "Rover e Scolte nell'elenco": "2",
    }
    # La redazione non vede quanti sono Rover e Scolte
    testo = pagina(entra(crea_utente("REDAZIONE_NEWSLETTER")), url)
    assert riquadri(testo) == {"Pubblico": "1", "Pubblici in uso": "0"}
    assert reverse("pubblici:giovani") not in testo.split("<main", 1)[1]


def test_elenco_vuoto(crea_utente, entra):
    testo = pagina(entra(crea_utente("SEGRETERIA")), reverse("pubblici:elenco"))
    assert "timone-vuoto" in testo
