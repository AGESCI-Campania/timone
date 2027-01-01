"""Pagina iniziale, testata, piè di pagina e componenti comuni (issue 14–17, 19, 20)."""

import re

import pytest
from django.template import Context, Template
from django.urls import reverse

from timone.core import cose_da_fare, menu
from timone.core.cose_da_fare import CosaDaFare
from timone.core.models import Impostazioni


def pagina(client, nome="home"):
    return client.get(reverse(nome)).content.decode()


def contenuto(html):
    return html.split("<main")[1].split("</main>")[0]


def test_tutte_le_funzioni_sono_quelle_del_menu(crea_utente, entra):
    utente = crea_utente("SEGRETERIA")
    corpo = contenuto(pagina(entra(utente)))
    for sezione, voci in menu.sezioni_visibili(utente):
        assert f'href="{reverse(sezione.url_name)}"' in corpo
        for voce in voci:
            assert f'href="{reverse(voce.url_name)}"' in corpo


def test_un_capo_non_vede_le_funzioni_della_segreteria(crea_utente, entra):
    corpo = contenuto(pagina(entra(crea_utente())))
    assert reverse("note_spese:panoramica") in corpo
    assert reverse("accounts:utenti") not in corpo and reverse("core:impostazioni") not in corpo


def test_cose_da_fare_con_numero_icona_e_urgenza(crea_utente, entra, monkeypatch):
    url = reverse("note_spese:lavoro") + "?stato=x"
    cosa = CosaDaFare("Note da verificare", url, 4, urgente=True)
    monkeypatch.setattr(cose_da_fare, "FONTI", [lambda u: [cosa]])
    corpo = contenuto(pagina(entra(crea_utente("SEGRETERIA"))))
    riquadro = re.search(
        r'<a href="[^"]+" class="timone-numero timone-numero--urgente">.*?</a>', corpo, re.S
    )
    assert riquadro and ">4<" in riquadro[0] and "Urgente: " in riquadro[0]
    assert "<svg" in riquadro[0]
    assert menu.icona_della_pagina(url) == "receipt"
    assert menu.icona_della_pagina("/non-esiste/") == menu.ICONA


@pytest.mark.parametrize(
    ("tipi", "con_capo", "atteso"),
    [(("SEGRETERIA",), False, False), ((), False, True), ((), True, False)],
)
def test_invito_a_collegarsi_solo_senza_capo_e_senza_ruolo(
    crea_utente, entra, tipi, con_capo, atteso
):
    utente = crea_utente(*tipi)
    if not con_capo:
        utente.capo = None
        utente.save()
    corpo = contenuto(pagina(entra(utente)))
    assert ("Per note spese e anticipi serve il tuo codice socio" in corpo) is atteso
    assert "theme-warning" not in corpo


@pytest.mark.parametrize("con_accesso", [True, False])
def test_testata_e_pie_di_pagina(client, crea_utente, entra, con_accesso):
    Impostazioni.objects.create(pk=1, email_segreteria="segreteria@example.org")
    html = pagina(entra(crea_utente()) if con_accesso else client)
    testata = html.split("<header>")[1].split("</header>")[0]
    assert "La piattaforma amministrativa di AGESCI Regione Campania" in testata
    assert "logo-testata" in testata and "EMBLEMA" not in testata
    piede = html.split("<footer")[1]
    assert "EMBLEMA_CAMPANIA_WHITE" in piede and "mailto:segreteria@example.org" in piede
    assert menu.MANUALE in piede and reverse("core:informativa") in piede


def test_il_manuale_sta_nel_menu_dell_account_e_non_in_quello_principale(crea_utente, entra):
    html = pagina(entra(crea_utente()))
    principale, account = html.split('class="ag-sidebar__user"')
    assert menu.MANUALE not in principale.split('id="agSidebar"')[1]
    assert menu.MANUALE in account.split("</dialog>")[0]


def test_senza_email_della_segreteria_resta_il_sito(client, db):
    piede = pagina(client).split("<footer")[1]
    assert "mailto:" not in piede and "campania.agesci.it" in piede


def test_i_componenti_proteggono_il_testo():
    html = Template(
        "{% load timone %}{% intestazione t icona='receipt' testo=t %}<b>x</b>{% endintestazione %}"
        "{% numero 0 t '/a/' %}{% vuoto t %}<i>y</i>{% endvuoto %}"
    ).render(Context({"t": "<script>"}))
    assert "<script>" not in html and "&lt;script&gt;" in html
    assert "<b>x</b>" in html and "<i>y</i>" in html and ">0<" in html


def test_una_sola_icona_valida():
    with pytest.raises(ValueError, match="non valido"):
        Template("{% load timone %}{% icona '../base' %}").render(Context())


def test_da_fare_parte_chiuso_ma_dice_quante_cose_ci_sono(crea_utente, entra, monkeypatch):
    url = reverse("note_spese:lavoro")
    cose = [CosaDaFare("Una", url, urgente=True), CosaDaFare("Due", url), CosaDaFare("Tre", url)]
    monkeypatch.setattr(cose_da_fare, "FONTI", [lambda u: cose])
    corpo = contenuto(pagina(entra(crea_utente())))
    testata = corpo.split("<summary>")[1].split("</summary>")[0]
    assert '<details class="timone-da-fare">' in corpo
    assert ">3</span>" in testata and "1 urgente" in testata
    assert corpo.count("<h1>") == 1

    monkeypatch.setattr(cose_da_fare, "FONTI", [])
    corpo = contenuto(pagina(entra(crea_utente())))
    assert "timone-da-fare" not in corpo and "Niente in sospeso." in corpo


def test_dei_moduli_e_aperto_solo_il_primo_e_uno_alla_volta(crea_utente, entra):
    corpo = contenuto(pagina(entra(crea_utente("SEGRETERIA"))))
    # Lo stesso `name` fa chiudere al browser il modulo aperto prima
    moduli = re.findall(r'<details class="timone-modulo" name="funzioni"( open)?>', corpo)
    assert len(moduli) >= 5 and moduli[0] and not any(moduli[1:])
    assert f'<li><a href="{reverse("note_spese:panoramica")}">Panoramica</a></li>' in corpo
    # Senza sottovoci non c'è niente da aprire: resta un collegamento
    assert f'<h3><a href="{reverse("core:impostazioni")}">' in corpo
