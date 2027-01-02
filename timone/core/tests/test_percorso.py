"""Breadcrumb in tutte le pagine interne (issue 26)."""

import re

import pytest
from django.conf import settings
from django.urls import reverse

from timone.core import menu

# Si aprono senza account, oppure da un link, o non hanno niente sopra
SENZA = {
    "accounts/accesso.html",
    "accounts/accesso_emergenza.html",
    "accounts/conferma_email.html",
    "accounts/richiesta.html",
    "accounts/richiesta_inviata.html",
    "core/home.html",
    "core/informativa.html",
    "gestione_account/ingresso.html",
    "note_spese/link.html",
    "note_spese/link_chiuso.html",
    "note_spese/link_con_account.html",
    "note_spese/link_non_valido.html",
}


def _voci(html):
    nav = re.search(r'<nav aria-label="percorso".*?</nav>', html, re.S)
    if not nav:
        return []
    righe = re.findall(r'<li class="breadcrumb-item".*?</li>', nav[0], re.S)
    trovate = []
    for riga in righe:
        url = re.search(r'href="([^"]+)"', riga)
        testo = re.sub(r"<[^>]+>", "", riga).strip()
        trovate.append((testo, url[1] if url else ""))
    return trovate


def _dal_menu():
    for sezione in menu._SEZIONI.values():
        yield sezione.url_name, sezione, None
        for voce in sezione.voci:
            if voce.url_name == "core:aggiornamenti":
                continue  # solo per chi è tecnico: l'amministratore ci arriva da «Impostazioni»
            yield voce.url_name, sezione, voce


@pytest.fixture
def admin(crea_utente, entra):
    return entra(crea_utente("ADMIN"))


def test_le_pagine_del_menu_dicono_dove_ci_si_trova(admin):
    viste = 0
    for url_name, sezione, voce in _dal_menu():
        risposta = admin.get(reverse(url_name))
        if risposta.status_code != 200 or url_name.startswith(("pubblici:", "gestione_account:")):
            continue
        voci = _voci(risposta.content.decode())
        if voce is None:
            assert voci == [], url_name  # la pagina del modulo non ha niente sopra, a parte casa
            continue
        viste += 1
        assert voci[0] == ("Pagina iniziale", "/"), url_name
        assert voci[1] == (sezione.etichetta, reverse(sezione.url_name)), url_name
        assert len(voci) >= 3 and not voci[-1][1], url_name
    assert viste > 15


def test_tornando_alle_impostazioni_si_riapre_la_sezione(admin):
    voci = _voci(admin.get(reverse("core:collegamento", args=["drive"])).content.decode())
    assert voci == [
        ("Pagina iniziale", "/"),
        ("Impostazioni", reverse("core:impostazioni") + "?apri=collegamenti#collegamenti"),
        ("Collegamenti", reverse("core:collegamenti")),
        ("Copie delle note spese su Google Drive", ""),
    ]


def test_il_percorso_sta_sotto_la_testata_e_sopra_il_menu(admin):
    html = admin.get(reverse("anagrafica:capi")).content.decode()
    testata, percorso = html.index("</header>"), html.index('class="timone-percorso"')
    assert testata < percorso < html.index('id="agSidebar"') < html.index("<main")


def test_scheda_di_un_capo(admin, crea_capo):
    capo = crea_capo(nome="Ada", cognome="<Prova>")
    html = admin.get(reverse("anagrafica:capo", args=[capo.pk])).content.decode()
    voci = _voci(html)
    assert [v[1] for v in voci[1:3]] == [
        reverse("anagrafica:panoramica"),
        reverse("anagrafica:capi"),
    ]
    assert "&lt;Prova&gt;" in html and "<Prova>" not in html


def test_pagine_del_proprio_account(crea_utente, entra):
    client = entra(crea_utente("IRO"))
    profilo = ("Il tuo profilo", reverse("accounts:profilo"))
    assert _voci(client.get(profilo[1]).content.decode())[1:] == [("Il tuo profilo", "")]
    html = client.get(reverse("accounts:deleghe")).content.decode()
    assert _voci(html)[1:] == [profilo, ("Le tue deleghe", "")]


def test_niente_percorso_in_home_e_senza_accesso(admin, client):
    assert _voci(admin.get("/").content.decode()) == []
    client.logout()
    assert _voci(client.get(reverse("core:informativa")).content.decode()) == []


def test_ogni_pagina_dice_dove_si_trova(admin):
    """Una pagina fuori dal menù scrive `block percorso`, oppure la view le passa `percorso`."""
    # Le ultime due si aprono solo a chi gestisce gli account o non è collegato a un capo
    dal_menu = {"core/impostazioni.html", "gestione_account/elenco.html"}
    dal_menu.add("accounts/collegamento.html")
    for url_name in [u for u, _, _ in _dal_menu()] + ["accounts:profilo"]:
        dal_menu |= {t.name for t in admin.get(reverse(url_name)).templates if t.name}
    radice = settings.BASE_DIR / "templates"
    mancano = []
    for file in radice.rglob("*.html"):
        nome, testo = file.relative_to(radice).as_posix(), file.read_text()
        if '{% extends "base.html" %}' not in testo or "{% block percorso %}" in testo:
            continue
        # Note spese e centri di costo lo passano dalle view
        if nome.split("/")[0] in ("note_spese", "centri") or nome in SENZA | dal_menu:
            continue
        mancano.append(nome)
    assert mancano == []
