"""Il client, con le risposte simulate: nessuna chiamata vera."""

import json
from decimal import Decimal
from types import SimpleNamespace

import httpx
import pytest

from timone.note_spese import openrouteservice as ors
from timone.note_spese import ricerca

VERA = ors.distanza_km
NAPOLI = SimpleNamespace(latitudine=Decimal("40.85"), longitudine=Decimal("14.27"))
ROMA = SimpleNamespace(latitudine=Decimal("41.90"), longitudine=Decimal("12.49"))


@pytest.fixture
def servizio(monkeypatch, settings):
    settings.OPENROUTESERVICE_API_KEY = "chiave-finta"
    richieste = []
    vero = httpx.Client

    def imposta(risposta):
        def gestisci(richiesta):
            richieste.append(richiesta)
            if isinstance(risposta, Exception):
                raise risposta
            return risposta

        monkeypatch.setattr(
            ors.httpx, "Client", lambda **k: vero(**k, transport=httpx.MockTransport(gestisci))
        )
        return richieste

    return imposta


def test_distanza(servizio):
    richieste = servizio(
        httpx.Response(200, json={"routes": [{"summary": {"distance": 225_450.0}}]})
    )
    assert VERA(NAPOLI, ROMA) == Decimal("225.5")
    corpo = json.loads(richieste[0].content)
    assert corpo["coordinates"] == [[14.27, 40.85], [12.49, 41.9]]  # prima la longitudine
    assert "chiave-finta" not in str(richieste[0].url)


@pytest.mark.parametrize(
    "risposta",
    [
        httpx.Response(500),
        httpx.Response(403, text="no"),
        httpx.Response(200, text="non json"),
        httpx.Response(200, json={"routes": []}),
        httpx.Response(200, json={"routes": [{"summary": {}}]}),
        httpx.ReadTimeout("lento"),
    ],
)
def test_guasti_senza_valori_indovinati(servizio, risposta, caplog):
    servizio(risposta)
    with pytest.raises(ors.ServizioNonDisponibile):
        VERA(NAPOLI, ROMA)
    assert "chiave-finta" not in caplog.text


def test_senza_chiave_non_chiama(settings):
    settings.OPENROUTESERVICE_API_KEY = ""
    with pytest.raises(ors.ServizioNonDisponibile):
        VERA(NAPOLI, ROMA)


@pytest.mark.django_db
def test_estero_scarta_l_italia_e_si_salva(servizio):
    def voce(nome, paese, sigla):
        return {
            "properties": {"name": nome, "country": paese, "country_a": sigla},
            "geometry": {"coordinates": [2.35, 48.85]},
        }

    dati = {"features": [voce("Parigi", "Francia", "FRA"), voce("Parigi", "Italia", "ITA")]}
    servizio(httpx.Response(200, json=dati))
    [scelta] = ricerca.cerca_estero("parigi")
    assert scelta.etichetta == "Parigi (Francia)"
    assert ricerca.CERCA["localita"]("parigi") == [scelta]
