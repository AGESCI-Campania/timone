"""Il client HTTP, con le risposte di Google simulate da `httpx.MockTransport`."""

import json
import logging
import time
from urllib.parse import parse_qs

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from google.auth import jwt

from timone.gruppi_google import client
from timone.gruppi_google.client import (
    MEMBER,
    ClientGruppi,
    ErroreGoogle,
    GiaMembro,
    GruppoSparito,
    IndirizzoOccupato,
    IndirizzoRifiutato,
)

GRUPPO = {"id": "g1", "email": "Capi-Tutti@example.org", "description": "segno"}


@pytest.fixture(scope="module")
def chiave_privata():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture
def chiave(settings, chiave_privata):
    pem = chiave_privata.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()
    dati = {
        "type": "service_account",
        "client_email": "timone@prova.example.org",
        "private_key": pem,
        "token_uri": "https://oauth2.googleapis.com/token",
    }
    settings.GRUPPI_SERVICE_ACCOUNT_JSON = json.dumps(dati)
    return dati


@pytest.fixture
def google(chiave, monkeypatch):
    """google(risposte...) -> client e richieste fatte. Le attese non fanno aspettare."""
    attese = []
    monkeypatch.setattr(time, "sleep", attese.append)

    def crea(*risposte, token=200):
        coda, richieste = list(risposte), []

        def rispondi(richiesta):
            if richiesta.url.host == "oauth2.googleapis.com":
                richieste.append(("token", richiesta))
                corpo = {"access_token": "gettone-segreto", "expires_in": 3600}
                return httpx.Response(token, json=corpo if token == 200 else {"error": "no"})
            richieste.append((richiesta.method, richiesta))
            risposta = coda.pop(0)
            if isinstance(risposta, Exception):
                raise risposta
            stato, corpo = risposta
            return httpx.Response(stato, json=corpo)

        c = ClientGruppi("example.org", (1, 2), httpx.MockTransport(rispondi))
        return c, richieste

    crea.attese = attese
    return crea


def negato(motivo):
    return 403, {"error": {"message": "x", "errors": [{"reason": motivo}]}}


def test_token_senza_delega(google, chiave_privata):
    c, richieste = google((200, GRUPPO))
    gruppo, certo = c.cerca("capi-tutti@example.org")
    assert certo and gruppo.indirizzo == "capi-tutti@example.org"
    corpo = parse_qs(richieste[0][1].content.decode())
    pubblica = chiave_privata.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    contenuto = jwt.decode(corpo["assertion"][0], certs=pubblica.decode(), verify=False)
    assert "sub" not in contenuto
    assert set(contenuto["scope"].split()) == set(client.AMBITI)
    assert richieste[1][1].headers["Authorization"] == "Bearer gettone-segreto"
    assert richieste[1][1].url.raw_path.endswith(b"/groups/capi-tutti%40example.org")


def test_chiave_da_file(settings, chiave, tmp_path, google):
    file = tmp_path / "chiave.json"
    file.write_text(json.dumps(chiave))
    settings.GRUPPI_SERVICE_ACCOUNT_JSON, settings.GRUPPI_SERVICE_ACCOUNT_FILE = "", str(file)
    assert google((200, GRUPPO))[0].cerca("g1")[0]


@pytest.mark.parametrize("json_chiave", ["non json", "{}", "[]"])
def test_chiave_sbagliata(settings, google, json_chiave):
    settings.GRUPPI_SERVICE_ACCOUNT_JSON = json_chiave
    with pytest.raises(ErroreGoogle, match="credenziali"):
        google()[0].gruppi()


def test_credenziali_rifiutate(google):
    with pytest.raises(ErroreGoogle, match="credenziali"):
        google(token=400)[0].gruppi()
    c, richieste = google((401, {}), (401, {}))
    with pytest.raises(ErroreGoogle, match="credenziali"):
        c.gruppi()
    assert [r[0] for r in richieste] == ["token", "GET", "token", "GET"]


def test_nuovi_tentativi(google):
    c, _ = google((503, {}), httpx.ConnectTimeout("capi@example.org"), (200, {"groups": [GRUPPO]}))
    assert len(c.gruppi()) == 1 and google.attese == [1, 2]
    c, _ = google((429, {}), negato("quotaExceeded"), (500, {}))
    with pytest.raises(ErroreGoogle, match="riproverà"):
        c.gruppi()


def test_pagine(google):
    c, richieste = google(
        (200, {"members": [{"id": "1", "email": "A@example.org"}], "nextPageToken": "p2"}),
        (200, {"members": [{"id": "2", "email": "b@example.org", "role": "OWNER"}]}),
    )
    uno, due = c.membri("g1")
    assert (uno.indirizzo, uno.ruolo, due.ruolo) == ("a@example.org", MEMBER, "OWNER")
    assert richieste[2][1].url.params["pageToken"] == "p2"


@pytest.mark.parametrize(
    ("risposte", "errore", "testo"),
    [
        ([negato("forbidden")], ErroreGoogle, "Groups Admin"),
        ([negato("accessNotConfigured")], ErroreGoogle, "Admin SDK API"),
        ([(418, {})], ErroreGoogle, "418"),
        ([(200, [])], ErroreGoogle, "non si legge"),
    ],
)
def test_errori(google, risposte, errore, testo):
    with pytest.raises(errore, match=testo):
        google(*risposte)[0].gruppi()


def test_errori_dei_membri(google):
    def aggiungi(*risposte, nuovo=False):
        c = google(*risposte)[0]
        return c.aggiungi("g1", "x@example.com", MEMBER, "ALL_MAIL", nuovo=nuovo)

    with pytest.raises(GiaMembro):
        aggiungi((409, {}))
    with pytest.raises(IndirizzoRifiutato):
        aggiungi((400, {}))
    with pytest.raises(IndirizzoRifiutato):
        aggiungi((404, {}), (200, GRUPPO))
    with pytest.raises(GruppoSparito):
        aggiungi((404, {}), (404, {}))
    # Un gruppo appena creato può non essere ancora visibile
    assert aggiungi((404, {}), (200, {"email": "x@example.com"}), nuovo=True).id == ""


def test_creare_ed_eliminare(google):
    with pytest.raises(IndirizzoOccupato):
        google((409, {}))[0].crea("capi-x@example.org", "X", "")
    google((404, {}))[0].elimina("g1")
    google((404, {}))[0].togli("g1", "m1")
    with pytest.raises(ErroreGoogle):
        google((403, {}))[0].elimina("g1")


def test_403_su_un_indirizzo_libero(google):
    c, _ = google((403, {}), (200, {"groups": []}))
    assert c.cerca("capi-x@example.org") == (None, False)


def test_controllo_del_collegamento(google):
    assert google((200, {"groups": [GRUPPO]}), (200, {}))[0].controlla() == []
    (problema,) = google((200, {}), negato("accessNotConfigured"))[0].controlla()
    assert "Groups Settings API" in problema


def test_log_ed_errori_senza_dati(google, caplog):
    caplog.set_level(logging.DEBUG)
    for nome in ("httpx", "httpcore"):
        assert logging.getLogger(nome).level == logging.WARNING
    c, _ = google(*[httpx.ConnectError("persona@example.com")] * 3)
    with pytest.raises(ErroreGoogle) as errore:
        c.membro("g1", "persona@example.com")
    assert errore.value.__suppress_context__ or errore.value.__context__ is None
    risposta = google((200, {"id": "1", "email": "persona@example.com"}))[0]
    risposta.membro("g1", "persona@example.com")
    for vietato in ("persona", "gettone-segreto", "PRIVATE KEY"):
        assert vietato not in caplog.text + str(errore.value)
