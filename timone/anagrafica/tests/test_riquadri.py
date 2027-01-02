"""Riquadri con i numeri nelle pagine dell'anagrafica."""

import html
import re

import pytest
from django.urls import reverse
from django.utils import timezone

from timone.accounts.models import Ruolo, User
from timone.anagrafica import doppioni, incarichi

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


def test_numeri_e_collegamenti_della_panoramica(crea_capo, crea_utente, entra):
    incarichi.carica_tipi_iniziali()
    crea_capo(codice_fiscale="AAAAAA80C45F839X")
    crea_capo(codice_fiscale="AAAAAA80C45F839X")
    doppioni.cerca_doppioni()
    testo = pagina(entra(crea_utente("SEGRETERIA")), reverse("anagrafica:panoramica"))
    vacanti = sum(q.vacanti for q in incarichi.quadro())
    assert riquadri(testo) == {
        "Capi attivi": "3",  # anche chi guarda è un capo
        "Posti vacanti negli incarichi regionali": str(vacanti),
        "Possibile doppione da controllare": "1",
    }
    for nome in ("capi", "incarichi", "doppioni", "esterni", "import_elenco"):
        assert f'href="{reverse(f"anagrafica:{nome}")}"' in testo
    for nome in ("zone", "gruppi"):
        assert f'href="{reverse(f"organizzazione:{nome}")}"' in testo


@pytest.mark.parametrize(
    "nome",
    [
        "anagrafica:capi",
        "anagrafica:esterni",
        "anagrafica:doppioni",
        "organizzazione:zone",
        "organizzazione:gruppi",
        "anagrafica:import_elenco",
    ],
)
def test_elenchi_vuoti(entra, nome):
    # Senza capo collegato: `crea_utente` creerebbe anche un capo, la sua zona e il suo gruppo
    segreteria = User.objects.create_user("segreteria@example.org", gruppi_letti_il=timezone.now())
    Ruolo.objects.create(utente=segreteria, tipo="SEGRETERIA", origine="SESTANTE")
    assert "timone-vuoto" in pagina(entra(segreteria), reverse(nome))


@pytest.mark.parametrize("ruoli", [(), ("IRO",), ("RR",), ("REDAZIONE_NEWSLETTER",)])
def test_i_numeri_non_li_vede_chi_non_gestisce_l_anagrafica(crea_utente, entra, ruoli):
    assert entra(crea_utente(*ruoli)).get(reverse("anagrafica:panoramica")).status_code == 403
