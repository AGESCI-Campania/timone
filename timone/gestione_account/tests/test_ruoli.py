"""Il contratto INTEGRAZIONE-RUOLI.md versione 1, con risposte finte."""

import httpx
import pytest

from timone.gestione_account import rete, ruoli
from timone.gestione_account.configurazione import controlla, piattaforma
from timone.gestione_account.ruoli import NonDisponibile, ruoli_di

from .conftest import risposta_ruoli


def chiedi(finti, risposta):
    finti.piattaforme["tana"] = risposta if callable(risposta) else lambda r: risposta
    return ruoli_di(piattaforma("tana"), uid="uid-1", email="a@example.org")


def con(**campi):
    return httpx.Response(200, json=risposta_ruoli("tana", "uid-1", **campi))


def test_trovata(finti):
    esito = chiedi(finti, con())
    assert esito.trovata and esito.attiva and not esito.per_email
    assert esito.ruoli[0].etichetta == "Responsabile della base"
    assert str(esito.ruoli[0].al) == "2027-09-30" and esito.ruoli[0].dal is None


def test_trovata_per_email_senza_ruoli_o_disattivata(finti):
    assert chiedi(finti, con(riconosciuta_per="email", ruoli=[])).per_email
    assert not chiedi(finti, con(attiva=False, ruoli=[])).attiva


@pytest.mark.parametrize("nome", ["non_trovata", "ambigua"])
def test_non_trovata_e_ambigua(finti, nome):
    esito = chiedi(finti, con(esito=nome, riconosciuta_per=None, attiva=None, ruoli=[]))
    assert not esito.trovata and esito.ambigua == (nome == "ambigua")


def test_campi_sconosciuti_ignorati(finti):
    dati = risposta_ruoli("tana", "uid-1", nuovo=1) | {"altro": {}}
    dati["persone"][0]["ruoli"][0]["colore"] = "viola"
    assert chiedi(finti, httpx.Response(200, json=dati)).ruoli


@pytest.mark.parametrize("stato", [301, 400, 401, 404, 422, 429, 500, 503])
def test_ogni_errore_e_non_disponibile(finti, stato):
    with pytest.raises(NonDisponibile):
        chiedi(finti, httpx.Response(stato, headers={"Location": "https://altro.example.org/"}))
    assert not finti.verso("altro.example.org")  # il token non segue i redirect


RUOLO = risposta_ruoli("tana", "x")["persone"][0]["ruoli"][0]


@pytest.mark.parametrize(
    "campi",
    [
        {"uid": "uid-2"},
        {"esito": "boh"},
        {"esito": "non_trovata"},
        {"esito": "non_trovata", "riconosciuta_per": None, "attiva": None},
        {"riconosciuta_per": None},
        {"attiva": None},
        {"attiva": False},
        {"ruoli": None},
        {"ruoli": ["RESPONSABILE"]},
        {"ruoli": [{**RUOLO, "origine": "altro"}]},
        {"ruoli": [{**RUOLO, "etichetta": ""}]},
        {"ruoli": [{**RUOLO, "etichetta": "x" * 201}]},
        {"ruoli": [{**RUOLO, "al": "30/09/2027"}]},
        {"ruoli": [{**RUOLO, "al": "2027-02-30"}]},
        {"ruoli": [{**RUOLO, "ambito": 3}]},
    ],
)
def test_persona_incoerente(finti, campi):
    with pytest.raises(NonDisponibile):
        chiedi(finti, con(**campi))


@pytest.mark.parametrize(
    "cambio", [{"versione": 2}, {"versione": True}, {"piattaforma": "plancia"}, {"persone": []}]
)
def test_risposta_incoerente(finti, cambio):
    with pytest.raises(NonDisponibile):
        chiedi(finti, httpx.Response(200, json=risposta_ruoli("tana", "uid-1") | cambio))


@pytest.mark.parametrize("corpo", ["", "<html>", "[]", "null", "[" * 100_000, "x" * 300_000])
def test_corpo_non_valido(finti, corpo):
    with pytest.raises(NonDisponibile):
        chiedi(finti, httpx.Response(200, text=corpo))


@pytest.mark.parametrize("errore", [httpx.ConnectError, httpx.ReadTimeout])
def test_rete_che_non_va(finti, errore):
    def cade(richiesta):
        raise errore("giù")

    with pytest.raises(NonDisponibile):
        chiedi(finti, cade)


def test_risposta_a_goccia_oltre_il_tempo(finti, monkeypatch):
    """Un byte ogni tanto non fa scattare il limite di httpx: conta il tempo in tutto."""
    adesso = iter(range(0, 1000, 2))
    monkeypatch.setattr(rete.time, "monotonic", lambda: next(adesso))
    assert ruoli.SECONDI == 3
    with pytest.raises(NonDisponibile):
        chiedi(finti, httpx.Response(200, content=(b" " for _ in range(5))))


@pytest.mark.parametrize(
    "campo, valore",
    [("indirizzo", "http://tana.example.org/api"), ("indirizzo", ""), ("token", "corto")],
)
def test_configurazione_incompleta(finti, settings, campo, valore):
    settings.RUOLI_PIATTAFORME[0][campo] = valore
    with pytest.raises(NonDisponibile):
        ruoli_di(piattaforma("tana"), uid="uid-1", email="a@example.org")
    assert not finti.richieste  # il token non parte
    (avviso,) = controlla(None)
    assert "tana" in avviso.msg and "t" * 40 not in avviso.msg


def test_il_token_non_si_vede(finti):
    assert "t" * 40 not in repr(piattaforma("tana"))


def test_ruolo_tecnico_arrivato_da_sestante():
    """Come lo manda Tana: un codice nuovo non rende «non disponibile» la risposta."""
    from timone.gestione_account.ruoli import _ruolo

    ruolo = _ruolo(
        {
            "codice": "TECNICO",
            "etichetta": "Amministratore tecnico",
            "origine": "sestante",
            "ambito": None,
            "dal": None,
            "al": None,
        }
    )
    assert ruolo.da_sestante and ruolo.etichetta == "Amministratore tecnico"
