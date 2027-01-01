"""Il menù laterale: gruppi, posizione attuale e menù dell'avatar."""

import re

import pytest
from django.conf import settings
from django.urls import reverse

from timone.core import menu


def gruppi(html):
    """[(aperto, etichetta)] dei gruppi a fisarmonica."""
    return [
        (bool(aperto), etichetta)
        for aperto, etichetta in re.findall(
            r'<details name="timone-menu"( open)?>\s*'
            r'<summary aria-label="Sottovoci di ([^"]+)"',
            html,
        )
    ]


def personale(html):
    blocco = html.split('class="ag-sidebar__user"')[1].split("</dialog>")[0]
    return re.findall(r'class="menu-item" href="([^"]+)"', blocco)


@pytest.mark.parametrize(
    ("pagina", "atteso"),
    [
        ("home", None),
        ("accounts:utenti", "Accessi"),
        ("accounts:richieste", "Accessi"),
        ("anagrafica:capi", "Anagrafica"),
        ("core:testi", None),  # «Impostazioni» è una voce sola, senza gruppo
        ("eventi:carica", "Eventi e bilanci"),
        ("pubblici:giovani", "Mailing list"),
        ("accounts:profilo", None),
        ("core:informativa", None),
    ],
)
def test_e_aperto_solo_il_gruppo_della_pagina(crea_utente, entra, pagina, atteso):
    html = entra(crea_utente("SEGRETERIA")).get(reverse(pagina)).content.decode()
    trovati = gruppi(html)
    assert len(trovati) > 5
    assert [etichetta for aperto, etichetta in trovati if aperto] == ([atteso] if atteso else [])


def test_il_nome_del_modulo_apre_la_sua_pagina_e_non_e_ripetuto(crea_utente, entra):
    url = reverse("anagrafica:panoramica")
    html = entra(crea_utente("ADMIN")).get(url).content.decode()
    barra = html.split('id="agSidebar"')[1].split("</dialog>")[0]
    assert "Panoramica" not in barra
    link = re.findall(rf'<a [^>]*href="{url}"[^>]*>', barra)
    assert len(link) == 1 and 'aria-current="page"' in link[0] and " active" in link[0]


def test_la_voce_della_pagina_e_segnata(crea_utente, entra):
    client = entra(crea_utente("SEGRETERIA"))
    html = client.get(reverse("accounts:richieste")).content.decode()
    attuali = re.findall(r'href="([^"]+)" aria-current="page"', html)
    assert attuali == [reverse("accounts:richieste")]


@pytest.mark.parametrize("pagina", ["core:impostazioni", "core:testi", "core:conservazione"])
def test_impostazioni_e_una_voce_sola(crea_utente, entra, pagina):
    html = entra(crea_utente("ADMIN")).get(reverse(pagina)).content.decode()
    attive = re.findall(r'class="ag-sidebar__nav-link active" href="([^"]+)"', html)
    assert attive == [reverse("core:impostazioni")]
    assert reverse("core:email") not in html.split("<main")[0]


def test_menu_dell_avatar(crea_utente, entra):
    profilo, esci = reverse("accounts:profilo"), reverse("account_logout")
    collega, iban = reverse("accounts:collegamento"), reverse("note_spese:profilo")
    comuni = [profilo, f"{profilo}#avvisi", menu.MANUALE, esci]

    senza_capo = crea_utente("SEGRETERIA")
    senza_capo.capo = None
    senza_capo.save()
    voci = personale(entra(senza_capo).get(reverse("accounts:profilo")).content.decode())
    assert set(voci) == {*comuni, collega}

    capo = crea_utente("IRO")
    risposta = entra(capo).get(reverse("accounts:profilo")).content.decode()
    assert set(personale(risposta)) == {*comuni, iban, reverse("accounts:deleghe")}
    assert 'id="avvisi"' in risposta


def test_senza_accesso_niente_menu(client, db):
    html = client.get(reverse("core:informativa")).content.decode()
    assert "agSidebar" not in html and reverse("account_login") in html


def test_ogni_icona_esiste():
    cartella = settings.BASE_DIR / "templates" / "icone"
    icone = {s.icona for s in menu._SEZIONI.values()} | {v.icona for _, v in menu._PERSONALI}
    assert [i for i in icone if not (cartella / f"{i}.svg").is_file()] == []
