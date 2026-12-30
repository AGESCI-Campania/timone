"""Il client HTTP: tentativi, limiti, formati e niente dati nei messaggi."""

import datetime
import gzip
import logging

import httpx
import pytest

from timone.newsletter.client import (
    ClientOneSignal,
    ErroreOneSignal,
    EsitoIncerto,
    FormatoIgnoto,
    NonTrovato,
    Rifiutato,
    leggi_attivita,
    leggi_etichette,
    leggi_utenti,
)

COLONNE = "id,identifier,device_type,tags,invalid_identifier,external_id,onesignal_id"


def collegato(*risposte, attese=(1, 2)):
    coda, richieste = list(risposte), []

    def rispondi(richiesta):
        richieste.append(richiesta)
        risposta = coda.pop(0)
        if isinstance(risposta, Exception):
            raise risposta
        return risposta

    c = ClientOneSignal("app-1", "chiave-segreta", attese, httpx.MockTransport(rispondi))
    return c, richieste


def r(stato, corpo=None, **intestazioni):
    return httpx.Response(stato, json=corpo or {}, headers=intestazioni)


def test_autenticazione_e_percorso():
    c, richieste = collegato(r(202))
    c.cambia_etichette("external_id", "a/b", {"zona": ""})
    assert richieste[0].headers["Authorization"] == "Key chiave-segreta"
    assert richieste[0].url.raw_path == b"/apps/app-1/users/by/external_id/a%2Fb"


def test_retry_after_vince_se_e_piu_lungo(senza_attese):
    c, richieste = collegato(r(429, **{"Retry-After": "7"}), r(503), r(202))
    c.cambia_etichette("external_id", "x", {})
    assert len(richieste) == 3 and senza_attese == [7, 2]


def test_retry_after_troppo_lungo_si_rimanda(senza_attese):
    c, _ = collegato(r(429, **{"Retry-After": "600"}))
    with pytest.raises(ErroreOneSignal) as errore:
        c.elimina_utente("external_id", "x")
    assert errore.value.attesa == 600 and senza_attese == []


@pytest.mark.parametrize("guasto", [httpx.ReadTimeout("x"), r(500), r(503)])
def test_la_creazione_non_si_ripete_se_l_esito_e_incerto(guasto):
    c, richieste = collegato(guasto)
    with pytest.raises(EsitoIncerto):
        c.crea_utente("u", "a@example.org", {})
    assert len(richieste) == 1


def test_la_creazione_si_ripete_solo_se_rifiutata_per_i_limiti():
    c, richieste = collegato(r(429), r(200))
    c.crea_utente("u", "a@example.org", {})
    assert len(richieste) == 2


@pytest.mark.parametrize(
    ("stato", "tipo"),
    [(400, Rifiutato), (409, Rifiutato), (404, NonTrovato), (401, ErroreOneSignal)],
)
def test_errori_senza_dati(stato, tipo, caplog):
    caplog.set_level(logging.DEBUG)
    c, _ = collegato(r(stato, {"errors": ["a@example.org"]}))
    with pytest.raises(tipo) as errore:
        c.crea_utente("u", "a@example.org", {})
    for testo in (str(errore.value), repr(errore.value.__cause__), caplog.text):
        assert "example.org" not in testo and "chiave-segreta" not in testo


def test_una_lettura_al_secondo(senza_attese):
    c, _ = collegato(r(200, {"segments": []}), r(200, {"segments": []}))
    c.segmenti()
    c.segmenti()
    assert len(senza_attese) == 1 and 0 < senza_attese[0] <= 1


def test_il_file_si_aspetta_e_non_riceve_la_chiave(senza_attese):
    testo = f"{COLONNE}\ns,a@example.org,11,{{}},f,,o1\n"
    c, richieste = collegato(
        r(200, {"csv_file_url": "https://file.example.org/f"}),
        r(404),
        httpx.Response(200, content=gzip.compress(testo.encode())),
    )
    assert [u.email for u in c.utenti()] == ["a@example.org"]
    assert all("Authorization" not in x.headers for x in richieste[1:])


def test_file_troncato_rifiutato():
    intero = gzip.compress(f"{COLONNE}\n".encode() * 50)
    c, _ = collegato(
        r(200, {"csv_file_url": "https://file.example.org/f"}),
        httpx.Response(200, content=intero[:-12]),
    )
    with pytest.raises(FormatoIgnoto):
        c.utenti()


def utenti(*righe, colonne=COLONNE):
    return leggi_utenti("\n".join([colonne, *righe]).encode())


def test_elenco_degli_iscritti():
    letti = utenti(
        's1,A@Example.org,11,"{""zona"": ""X""}",f,e1,o1',
        "s2,b@example.org,11,,t,,o2",
        "s3,gettone-push,1,,f,,o3",
    )
    assert [(u.email, u.disiscritto) for u in letti] == [
        ("a@example.org", False),
        ("b@example.org", True),
    ]
    assert letti[0].etichette == {"zona": "X"} and letti[0].external_id == "e1"


@pytest.mark.parametrize(("quando", "tipo"), [("1700000000", "1"), ("", "-31"), ("", "-2.0")])
def test_basta_un_segnale_per_essere_disiscritti(quando, tipo):
    colonne = f"{COLONNE},unsubscribed_at,notification_types"
    [utente] = utenti(f"s,a@example.org,11,,f,,o,{quando},{tipo}", colonne=colonne)
    assert utente.disiscritto


def test_se_non_si_capisce_chi_e_disiscritto_ci_si_ferma():
    with pytest.raises(FormatoIgnoto):
        utenti("s,a@example.org,11,,forse,,o")
    with pytest.raises(FormatoIgnoto):
        utenti("s,a@example.org", colonne="id,identifier")
    with pytest.raises(FormatoIgnoto):
        utenti("s,a@example.org,11")  # riga incompleta
    with pytest.raises(FormatoIgnoto):
        leggi_utenti(b"")


def test_etichette_in_piu_forme():
    assert leggi_etichette('{"a": "1", "b": ""}') == {"a": "1"}
    assert leggi_etichette('"a"=>"1", "b"=>NULL') == {"a": "1"}
    assert leggi_etichette("") == {}
    assert leggi_etichette("qualcosa") is None


def test_attivita_una_riga_per_persona():
    esiti = leggi_attivita(
        b"External ID,Confirmed Receipt,Clicked,Unsubscribed\nx,true,2026-01-01,\ny,true,,\n"
    )
    assert esiti["x"].cliccato is True and esiti["y"].cliccato is False
    assert esiti["x"].aperto is None and esiti["y"].disiscritto is False


def test_attivita_una_riga_per_evento():
    esiti = leggi_attivita(
        b"external_id,event\nx,message.email.delivered\ny,message.email.delivered\n"
        b"x,message.email.opened\n"
    )
    assert esiti["x"].aperto is True and esiti["y"].aperto is False
    assert esiti["x"].cliccato is None


def test_attivita_illeggibile():
    with pytest.raises(FormatoIgnoto):
        leggi_attivita(b"a,b\n1,2\n")


def test_messaggi():
    recente = {"queued_at": 1_798_620_000, "completed_at": 1_798_620_060, "remaining": 0}
    voci = [
        {
            "id": "m1",
            "name": "Notiziario",
            "included_segments": ["Capi"],
            "platform_delivery_stats": {
                "email": {"successful": 10, "received": 9, "unique_opens": 4}
            },
            **recente,
        },
        {"id": "m2", "platform_delivery_stats": {"chrome_web_push": {}}, **recente},
        {"id": "m3", "email_subject": "Annullata", "canceled": True, **recente},
        {"id": "m4", "email_subject": "Vecchia", "queued_at": 1_600_000_000},
    ]
    c, _ = collegato(r(200, {"notifications": voci}))
    [m] = c.messaggi(datetime.datetime(2026, 12, 1, tzinfo=datetime.UTC))
    assert (m.id, m.nome, m.segmenti) == ("m1", "Notiziario", ["Capi"])
    assert m.numeri["aperture"] == 4 and m.numeri["clic"] is None
