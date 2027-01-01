"""Riquadri con i numeri nell'elenco delle mailing list."""

import html
import re

import pytest
from django.urls import reverse

from timone.gruppi_google.models import MailingList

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


def test_numeri_per_la_segreteria(lista, temporanea, segretaria, entra):
    MailingList.objects.filter(pk=lista.pk).update(accesa=True, problema="Da vedere")
    testo = pagina(entra(segretaria), reverse("gruppi_google:elenco"))
    assert riquadri(testo) == {
        "Mailing list": "2",
        "Lista accesa": "1",
        "Lista da controllare": "1",
        "Pubblico": "1",
    }
    assert "timone-numero--urgente" in testo


def test_la_redazione_non_vede_i_numeri_sullo_stato(lista, temporanea, crea_utente, entra):
    MailingList.objects.filter(pk=lista.pk).update(accesa=True, problema="Da vedere")
    client = entra(crea_utente("REDAZIONE_NEWSLETTER"))
    testo = pagina(client, reverse("gruppi_google:elenco"))
    assert riquadri(testo) == {"Mailing list": "2", "Pubblico": "1"}
    assert "timone-numero--urgente" not in testo


def test_elenco_vuoto(crea_utente, entra):
    nuova = reverse("gruppi_google:nuova")
    testo = pagina(entra(crea_utente("SEGRETERIA")), reverse("gruppi_google:elenco"))
    assert "timone-vuoto" in testo and "timone-numero--urgente" not in testo
    testo = pagina(entra(crea_utente("REDAZIONE_NEWSLETTER")), reverse("gruppi_google:elenco"))
    assert "timone-vuoto" in testo and nuova not in testo
