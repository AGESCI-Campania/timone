"""Testi delle email, canali degli avvisi, informativa, impostazioni e aggiornamento dal web."""

import base64
import json
import re
import time
from types import SimpleNamespace

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.urls import reverse

from timone.accounts import profilo
from timone.core import aggiornamenti, canali, cose_da_fare, informativa, limiti, testi
from timone.core.models import (
    IscrizionePush,
    ReleaseGitHub,
    RichiestaAggiornamento,
    TestoEmail,
    VersioneInformativa,
)
from timone.core.notifiche import Avviso, avvisa

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _cache_pulita():
    cache.clear()


@pytest.fixture
def al_commit(django_capture_on_commit_callbacks):
    return lambda: django_capture_on_commit_callbacks(execute=True)


def _b64(dati: bytes) -> str:
    return base64.urlsafe_b64encode(dati).rstrip(b"=").decode()


# --- Testi --------------------------------------------------------------------------------

PROVA = testi.ModelloTesto(
    "prova",
    "Prova",
    "Per {nome}",
    "Ciao {nome}\n\n{link}",
    {"link": testi.Variabile("Link", "x", True)},
)


def test_nei_testi_non_si_esegue_niente():
    valori = {
        "nome": "{link} {{ 7|add:1 }} <script>alert(1)</script>",
        "link": "https://x.example/?a=1&b=2",
    }
    oggetto, testo, html = testi.componi(PROVA, "A {nome}\nBcc: x", "{nome} {link}", valori)
    assert "\n" not in oggetto  # nessuna intestazione aggiunta
    assert "{link} {{ 7|add:1 }}" in testo  # i valori non si interpretano
    assert "<script>" not in html and "&lt;script&gt;" in html
    assert '<a href="https://x.example/?a=1&amp;b=2">' in html
    assert (
        testi.sostituisci("{nome.__class__} {0} {nome!r}", valori)
        == "{nome.__class__} {0} {nome!r}"
    )
    assert "<a" not in testi.in_html("javascript:alert(1)")


def test_variabili_controllate():
    assert testi.controlla(PROVA, "x", "{link}") == []
    assert "non ammesse" in testi.controlla(PROVA, "{altro}", "{link}")[0]
    assert "indispensabile" in testi.controlla(PROVA, "x", "senza link")[0]
    with pytest.raises(ValueError, match="Testo rotto"):
        testi.registra_modello(testi.ModelloTesto("rotto", "x", "{ignota}", "x"))


TestoEmail.__test__ = False  # type: ignore[attr-defined] # non è una classe di test


def test_modifica_anteprima_e_ritorno_all_originale(entra, crea_utente, al_commit, mailoutbox):
    client, pagina = entra(crea_utente("SEGRETERIA")), reverse("core:testo", args=["avviso"])
    dati = {"oggetto": "Nuovo: {titolo}", "corpo": "Testo cambiato. {testo}"}
    contenuto = client.post(pagina, {**dati, "azione": "anteprima"}).content.decode()
    assert "Testo cambiato. C&#x27;è una nota" in contenuto
    assert not TestoEmail.objects.exists()
    errata = client.post(pagina, {**dati, "corpo": "{testo} {segreto}", "azione": "salva"})
    assert "Variabili non ammesse" in errata.content.decode()
    client.post(pagina, {**dati, "azione": "salva"})
    destinatario = crea_utente()
    with al_commit():
        avvisa([destinatario], Avviso("Titolo", "Corpo", url="/"))
    assert mailoutbox[0].subject == "[Timone] Nuovo: Titolo"
    client.post(pagina, {"azione": "originale"})
    with al_commit():
        avvisa([destinatario], Avviso("Titolo", "Corpo", url="/"))
    assert mailoutbox[1].subject == "[Timone] Titolo"


# --- Email --------------------------------------------------------------------------------


def test_email_html_e_testo_con_collegamento_interno(crea_utente, al_commit, mailoutbox, settings):
    settings.BASE_URL = "https://timone.example.org"
    utente = crea_utente()
    with al_commit():
        avvisa([utente], Avviso("Titolo", "Riga <b>uno</b>", url="/bilanci/"))
        avvisa([utente], Avviso("Titolo", "Riga", url="//cattivo.example/"))
    primo, secondo = mailoutbox
    html = primo.alternatives[0].content
    assert primo.to == [utente.email]
    assert "https://timone.example.org/bilanci/" in primo.body
    assert 'href="https://timone.example.org/bilanci/"' in html
    assert "Riga <b>uno</b>" in primo.body and "&lt;b&gt;" in html
    assert "cattivo" not in secondo.body + secondo.alternatives[0].content


def test_email_avvisi_confermata_dal_link(client, entra, crea_utente, al_commit, mailoutbox):
    utente = crea_utente()
    with al_commit():
        entra(utente).post("/profilo/", {"azione": "email", "email": "avvisi@example.org"})
    utente.refresh_from_db()
    assert utente.indirizzo_avvisi == utente.email  # non ancora
    link = re.search(r"/profilo/conferma-email/\S+", mailoutbox[0].body)
    assert link and mailoutbox[0].to == ["avvisi@example.org"]
    client.logout()
    assert client.get(link[0]).status_code == 200
    utente.refresh_from_db()
    assert utente.email_avvisi == ""  # aprire il link non basta
    client.post(link[0])
    utente.refresh_from_db()
    assert utente.indirizzo_avvisi == "avvisi@example.org"
    client.post(link[0].replace("conferma-email/", "conferma-email/x"))
    assert client.get(link[0]).status_code == 302  # già usato


def test_link_di_conferma_vecchio_non_vale(crea_utente, al_commit, mailoutbox):
    utente = crea_utente()
    with al_commit():
        profilo.cambia_email_avvisi(utente, "prima@example.org")
        profilo.cambia_email_avvisi(utente, "seconda@example.org")
    gettone = re.search(r"conferma-email/(\S+)/", mailoutbox[0].body)
    assert gettone
    with pytest.raises(ValidationError):
        profilo.conferma_email_avvisi(gettone[1])


# --- Notifiche push -----------------------------------------------------------------------

ENDPOINT = "https://fcm.googleapis.com/fcm/send/abc"


@pytest.fixture
def vapid(settings):
    chiave = ec.generate_private_key(ec.SECP256R1())
    pubblica = chiave.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    settings.VAPID_PRIVATE_KEY = _b64(chiave.private_numbers().private_value.to_bytes(32, "big"))
    settings.VAPID_PUBLIC_KEY = _b64(pubblica)


def _iscrizione(endpoint=ENDPOINT) -> dict:
    chiave = ec.generate_private_key(ec.SECP256R1()).public_key()
    punto = chiave.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    return {"endpoint": endpoint, "keys": {"p256dh": _b64(punto), "auth": _b64(b"0" * 16)}}


@pytest.fixture
def servizio_push(monkeypatch):
    """Il servizio push del browser: registra le chiamate e risponde con `stato`."""
    finto = SimpleNamespace(stato=201, chiamate=[])

    def post(sessione, url, **opzioni):
        finto.chiamate.append((url, opzioni))
        return SimpleNamespace(
            status_code=finto.stato, reason="", text="", headers={}, ok=finto.stato < 300
        )

    monkeypatch.setattr("requests.Session.post", post)
    return finto


def test_push_inviata_cifrata(vapid, servizio_push, crea_utente, al_commit):
    utente = crea_utente()
    profilo.iscrivi_push(utente, _iscrizione(), "Prova")
    with al_commit():
        avvisa([utente], Avviso("Titolo", "Testo riservato", url="/"))
    ((url, opzioni),) = servizio_push.chiamate
    assert url == ENDPOINT
    assert b"Testo riservato" not in opzioni["data"]
    assert "vapid" in str(opzioni["headers"]).lower()


@pytest.mark.parametrize(("stato", "restano"), [(404, 0), (410, 0), (500, 1), (201, 1)])
def test_iscrizioni_scadute_eliminate(vapid, servizio_push, crea_utente, stato, restano):
    utente = crea_utente()
    profilo.iscrivi_push(utente, _iscrizione(), "Prova")
    servizio_push.stato = stato
    canali.push(utente, Avviso("Titolo", "Testo"))
    assert IscrizionePush.objects.count() == restano


def test_push_spente_dalla_preferenza_o_senza_chiavi(vapid, servizio_push, crea_utente, settings):
    utente = crea_utente()
    profilo.iscrivi_push(utente, _iscrizione(), "Prova")
    utente.push_attive = False
    canali.push(utente, Avviso("Titolo", "Testo"))
    utente.push_attive, settings.VAPID_PRIVATE_KEY = True, ""
    canali.push(utente, Avviso("Titolo", "Testo"))
    assert servizio_push.chiamate == []


@pytest.mark.parametrize(
    "endpoint",
    [
        "http://fcm.googleapis.com/x",
        "https://169.254.169.254/",
        "https://localhost/",
        "https://fcm.googleapis.com.cattivo.example/",
        "https://fcm.googleapis.com:8443/",
        "https://utente@fcm.googleapis.com/",
        "https://cattivo.example/?push.apple.com",
    ],
)
def test_solo_i_servizi_push_noti(vapid, entra, crea_utente, endpoint):
    risposta = entra(crea_utente()).post(
        "/profilo/notifiche/", json.dumps(_iscrizione(endpoint)), content_type="application/json"
    )
    assert risposta.status_code == 400
    assert not IscrizionePush.objects.exists()


def test_iscrizione_dal_browser_e_rimozione(vapid, entra, crea_utente):
    utente = crea_utente()
    client = entra(utente)
    dati = json.dumps(_iscrizione())
    for _ in range(2):
        client.post("/profilo/notifiche/", dati, content_type="application/json")
    iscrizione = IscrizionePush.objects.get()
    assert "Togli" in client.get("/profilo/").content.decode()
    elimina = reverse("accounts:push_elimina", args=[iscrizione.pk])
    assert entra(crea_utente()).post(elimina).status_code == 404
    entra(utente).post(elimina)
    assert not IscrizionePush.objects.exists()


def test_service_worker_solo_installazione_e_notifiche(client):
    testo = client.get("/sw.js").content.decode()
    assert "badge-notifiche-96.png" in testo and "notificationclick" in testo


# --- Limiti, cose da fare, informativa -------------------------------------------------------


def test_limite_a_finestra(monkeypatch):
    assert [limiti.consenti("x", 1, massimo=2, secondi=60) for _ in range(3)] == [True, True, False]
    assert limiti.consenti("x", 2, massimo=2, secondi=60)
    dopo = time.time() + 61
    monkeypatch.setattr(limiti.time, "time", lambda: dopo)
    assert limiti.consenti("x", 1, massimo=2, secondi=60)


def test_cose_da_fare(entra, crea_utente, monkeypatch):
    def rotta(utente):
        raise RuntimeError

    voce = cose_da_fare.CosaDaFare("Note da verificare", "/note-spese/", 3)
    monkeypatch.setattr(cose_da_fare, "FONTI", [rotta, lambda utente: [voce]])
    contenuto = entra(crea_utente()).get("/").content.decode()
    assert "Note da verificare" in contenuto


def test_informativa_bozza_versioni_e_pubblicazione(client, entra, crea_utente):
    informativa.carica_prima_bozza()
    informativa.carica_prima_bozza()
    assert VersioneInformativa.objects.count() == 1
    pagina = client.get("/informativa/").content.decode()
    assert "Bozza." in pagina and "80094100635" in pagina
    modifica = reverse("core:informativa_modifica")
    segreteria = entra(crea_utente("SEGRETERIA"))
    assert segreteria.post(modifica, {"azione": "pubblica"}).status_code == 403
    admin = entra(crea_utente("ADMIN"))
    admin.post(modifica, {"azione": "salva", "testo": "[Da completare: recapiti]"})
    admin.post(modifica, {"azione": "pubblica"})
    assert informativa.pubblicata() is None  # ci sono ancora parti da completare
    admin.post(modifica, {"azione": "salva", "testo": "## Uno\n\n<b>testo</b>\n- voce"})
    admin.post(modifica, {"azione": "pubblica"})
    pagina = client.get("/informativa/").content.decode()
    assert "Bozza." not in pagina
    assert "<h2>Uno</h2>" in pagina and "&lt;b&gt;" in pagina and "<li>voce</li>" in pagina
    # Una versione pubblicata non cambia: la modifica successiva è una bozza nuova
    admin.post(modifica, {"azione": "salva", "testo": "Versione due"})
    assert "Versione due" not in client.get("/informativa/").content.decode()
    assert VersioneInformativa.objects.count() == 2


def test_il_testo_approvato_si_pubblica_senza_modifiche(client, entra, crea_utente):
    informativa.carica_prima_bozza()
    entra(crea_utente("ADMIN")).post(reverse("core:informativa_modifica"), {"azione": "pubblica"})
    pubblicata = informativa.pubblicata()
    assert pubblicata and pubblicata.testo == informativa.PRIMA_BOZZA
    assert "Bozza." not in client.get("/informativa/").content.decode()


def test_impostazioni(entra, crea_utente):
    client = entra(crea_utente("SEGRETERIA"))
    client.post("/impostazioni/", {"email_segreteria": "segreteria@example.org"})
    from timone.core.models import Impostazioni

    riga = Impostazioni.corrente()
    assert (riga.email_segreteria, riga.richieste_accesso_aperte) == (
        "segreteria@example.org",
        False,
    )
    assert "chiedi l'accesso" not in client.get("/accounts/login/").content.decode()


# --- Aggiornamento dal web ----------------------------------------------------------------

PAGINA = "/impostazioni/aggiornamenti/"


@pytest.fixture
def cartella(settings, tmp_path):
    settings.AGGIORNAMENTI_DIR = tmp_path
    (tmp_path / "installato").touch()
    ReleaseGitHub.objects.create(pk=1, versione="v99.0.0")
    return tmp_path


def _recente(client, secondi=0) -> None:
    sessione = client.session
    prova = {"method": "socialaccount", "provider": "sestante", "at": time.time() - secondi}
    sessione["account_authentication_methods"] = [prova]
    sessione["account_authentication_methods_user"] = sessione["_auth_user_id"]
    sessione.save()


def test_solo_l_amministratore_aggiorna(entra, crea_utente):
    assert entra(crea_utente("SEGRETERIA")).get(PAGINA).status_code == 403
    assert entra(crea_utente("ADMIN")).get(PAGINA).status_code == 200


def test_spento_finche_non_installato(entra, crea_utente, cartella):
    (cartella / "installato").unlink()
    client = entra(crea_utente("ADMIN"))
    _recente(client)
    assert "non è attivo" in client.get(PAGINA).content.decode()
    client.post(PAGINA, {"azione": "aggiorna", "versione": "v99.0.0"})
    assert not (cartella / "richiesta.json").exists()


def test_serve_un_accesso_recente(entra, crea_utente, cartella):
    client = entra(crea_utente("ADMIN"))
    _recente(client, secondi=3600)
    client.post(PAGINA, {"azione": "aggiorna", "versione": "v99.0.0"})
    assert not (cartella / "richiesta.json").exists()


def test_giro_dell_aggiornamento(entra, crea_utente, cartella):
    client = entra(crea_utente("ADMIN"))
    _recente(client)
    client.post(PAGINA, {"azione": "aggiorna", "versione": "v98.0.0"})
    assert not RichiestaAggiornamento.objects.exists()  # solo l'ultima
    client.post(PAGINA, {"azione": "aggiorna", "versione": "v99.0.0"})
    richiesta = RichiestaAggiornamento.objects.get()
    file = cartella / "richiesta.json"
    assert json.loads(file.read_text()) == {"id": richiesta.pk, "versione": "v99.0.0"}
    client.post(PAGINA, {"azione": "aggiorna", "versione": "v99.0.0"})
    assert RichiestaAggiornamento.objects.count() == 1
    file.unlink()  # il server l'ha presa in carico
    client.post(PAGINA, {"azione": "annulla"})
    stato = {
        "id": richiesta.pk,
        "messaggio": "Backup",
        "percentuale": 20,
        "esito": None,
        "log": ["a"],
    }
    (cartella / "stato.json").write_text(json.dumps(stato))
    assert "data-in-corso" in client.get(PAGINA).content.decode()
    (cartella / "stato.json").write_text(json.dumps({**stato, "esito": "completato"}))
    client.get(PAGINA)
    richiesta.refresh_from_db()
    assert (richiesta.stato, richiesta.percentuale) == ("COMPLETATO", 20)


def test_il_tecnico_aggiorna_ma_non_vede_chi_lo_ha_chiesto(entra, crea_utente, cartella):
    admin = crea_utente("ADMIN")
    RichiestaAggiornamento.objects.create(
        versione="v1.0.0", versione_partenza="0.9.0", richiesta_da=admin, stato="COMPLETATO"
    )
    assert admin.nome_visibile in entra(crea_utente("ADMIN")).get(PAGINA).content.decode()
    client = entra(crea_utente("TECNICO"))
    pagina = client.get(PAGINA).content.decode()
    assert "da 0.9.0 a v1.0.0" in pagina
    assert admin.nome_visibile not in pagina and admin.email not in pagina
    _recente(client)
    client.post(PAGINA, {"azione": "aggiorna", "versione": "v99.0.0"})
    assert RichiestaAggiornamento.objects.filter(versione="v99.0.0").exists()


def test_annulla_prima_dell_avvio(crea_utente, cartella):
    admin = crea_utente("ADMIN")
    richiesta = aggiornamenti.richiedi(admin, "v99.0.0")
    aggiornamenti.annulla(admin)
    richiesta.refresh_from_db()
    assert richiesta.stato == "ANNULLATO"
    assert not (cartella / "richiesta.json").exists()


def test_controllo_della_release(monkeypatch):
    def risposta(stato, dati):
        richiesta = httpx.Request("GET", aggiornamenti.URL_ULTIMA_RELEASE)
        return lambda *a, **k: httpx.Response(stato, json=dati, request=richiesta)

    dati = {"tag_name": "v99.1.0", "body": "Novità", "html_url": "javascript:x"}
    monkeypatch.setattr(httpx, "get", risposta(200, dati))
    release = aggiornamenti.controlla_release()
    assert (release.versione, release.url, release.errore) == ("v99.1.0", "", "")
    assert aggiornamenti.disponibile()
    monkeypatch.setattr(httpx, "get", risposta(404, {}))
    assert "Nessuna release" in aggiornamenti.controlla_release().errore


# --- Tutte le pagine rispettano la CSP ------------------------------------------------------


def test_pagine_senza_codice_ne_stili_inline(entra, crea_utente, crea_capo, vapid, cartella):
    informativa.carica_prima_bozza()
    admin, persona, capo = crea_utente("ADMIN"), crea_utente("REDAZIONE_NEWSLETTER"), crea_capo()
    iro = crea_utente("IRO")
    comuni = ["/", "/profilo/", "/informativa/", "/accounts/login/", "/richiesta-accesso/"]
    gestione = [
        "/accessi/",
        "/accessi/?mostra=inviti&q=a",
        f"/accessi/utente/{persona.pk}/",
        "/accessi/capi/?q=" + capo.cognome,
        f"/accessi/capi/{capo.pk}/ruolo/",
        "/accessi/richieste/",
        "/impostazioni/",
        "/impostazioni/testi/",
        *(f"/impostazioni/testi/{m.codice}/" for m in testi.modelli()),
        "/impostazioni/informativa/",
        PAGINA,
    ]
    for utente, pagine in ((admin, comuni + gestione), (iro, ["/profilo/deleghe/"])):
        client = entra(utente)
        for pagina in pagine:
            risposta = client.get(pagina)
            contenuto = risposta.content.decode()
            assert risposta.status_code == 200, pagina
            assert "Content-Security-Policy" in risposta.headers
            assert not re.search(r"<script(?![^>]*\bsrc=)|<style|\sstyle=|\son\w+=", contenuto), (
                pagina
            )
            assert not re.search(r"\b(IRO|RR|CDC|[DAV]-\d\d)\b", contenuto), pagina
