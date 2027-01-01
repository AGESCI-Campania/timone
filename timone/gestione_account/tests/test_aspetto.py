import httpx
import pytest

from timone.gestione_account.icone import icona, iniziali

from .conftest import risposta_ruoli

pytestmark = pytest.mark.django_db


def html(risposta):
    return " ".join(risposta.content.decode().split())


@pytest.mark.parametrize("codice", ["tana", "plancia"])
def test_icona_copiata_in_timone(codice):
    assert icona(codice) == f"/static/timone/img/piattaforme/{codice}.png"


@pytest.mark.parametrize("codice", ["nuova", "", "../pwa/icona-96", "a/b"])
def test_senza_copia_nessuna_icona(codice):
    assert icona(codice) == ""


def test_iniziali():
    assert iniziali("Nuova") == "N"
    assert iniziali("base scout regionale") == "BS"


def test_riquadri_con_icone_e_iniziali(finti, settings, collegato):
    settings.RUOLI_PIATTAFORME = [
        *settings.RUOLI_PIATTAFORME,
        {**settings.RUOLI_PIATTAFORME[0], "codice": "nuova", "nome": "Casa Nuova"},
    ]
    pagina = html(collegato.get("/account/1/"))
    assert pagina.count("<h1") == 1 and pagina.count('class="account-piattaforma"') == 4
    for file in ("pwa/icona-96.png", "piattaforme/tana.png", "piattaforme/plancia.png"):
        assert f'src="/static/timone/img/{file}" alt=""' in pagina
    assert 'aria-hidden="true">CN</span>' in pagina and "piattaforme/nuova" not in pagina
    assert "style=" not in pagina and "timone/css/account.css" in pagina


def test_ruoli_globali_come_etichette(finti, collegato):
    assert "nessuno <span" in html(collegato.get("/account/1/"))
    finti.account[1]["groups_obj"] = [{"name": "segreteria"}]
    assert 'badge theme-primary">Segreteria regionale<' in html(collegato.get("/account/1/"))


def test_ruolo_con_ambito_date_e_provenienza(finti, collegato):
    ruolo = {
        "codice": "R",
        "etichetta": "Custode",
        "origine": "sestante",
        "ambito": "Base di prova",
        "dal": "2026-10-01",
        "al": "2027-09-30",
    }
    finti.piattaforme["tana"] = lambda r: httpx.Response(
        200, json=risposta_ruoli("tana", "uid-1", ruoli=[ruolo])
    )
    pagina = html(collegato.get("/account/1/ruoli/tana/"))
    for testo in ("Custode", "Ambito: Base di prova", "Dal 01/10/2026 al 30/09/2027"):
        assert testo in pagina
    assert "Assegnato da Sestante" in pagina


@pytest.mark.parametrize(
    ("campi", "testo"),
    [
        ({"attiva": False, "ruoli": []}, "su questa piattaforma è disattivato"),
        ({"ruoli": []}, "Ha un account, senza ruoli"),
        ({"riconosciuta_per": "email"}, "Trovata per email"),
        (
            {"esito": "ambigua", "riconosciuta_per": None, "attiva": None, "ruoli": []},
            "Più account possibili",
        ),
        (
            {"esito": "non_trovata", "riconosciuta_per": None, "attiva": None, "ruoli": []},
            "Nessun ruolo comunicato",
        ),
    ],
)
def test_casi_di_un_riquadro(finti, collegato, campi, testo):
    finti.piattaforme["tana"] = lambda r: httpx.Response(
        200, json=risposta_ruoli("tana", "uid-1", **campi)
    )
    assert testo in html(collegato.get("/account/1/ruoli/tana/"))


def test_elenco_vuoto_e_piattaforme_come_etichette(finti, collegato):
    assert "timone-vuoto" in html(collegato.post("/account/", {"q": "nessuno-così"}))
    finti.account[2]["is_active"] = True
    pagina = html(collegato.post("/account/", {"q": "luca"}))
    assert 'badge theme-secondary">Tana<' in pagina and pagina.count("<h1") == 1


def test_intestazione_all_ingresso(finti, operatore, entra):
    pagina = html(entra(operatore).get("/account/"))
    assert "timone-intestazione" in pagina and pagina.count("<h1") == 1
