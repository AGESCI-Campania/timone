"""Mailpit come modo di invio: nessuna email vera, e la sua interfaccia solo per amministratori."""

import json
import smtplib

import httpx
import pytest
from django.core.cache import cache
from django.core.mail import EmailMessage
from django.core.management import call_command
from django.test import Client
from django.urls import reverse

from timone.core import configurazione, gmail, posta, testi, views_mailpit
from timone.core import mail as posta_core
from timone.core.log import AvvisoErrori
from timone.core.models import Configurazione, Storico

from .chiavi import chiave_finta

pytestmark = pytest.mark.django_db

EMAIL, RADICE = reverse("core:email"), reverse("core:mailpit")
AVVISO = "Le email non escono: vanno a Mailpit"
CONFERMA = "conferma_invio_vero"
STESSA = {"Origin": "http://testserver", "Sec-Fetch-Site": "same-origin"}
ID = "2RChVVxrGIawcGwZgfweyM"
SMTP = {
    "azione": "smtp",
    "smtp-smtp_server": "smtp.example.org",
    "smtp-smtp_porta": "587",
    "smtp-smtp_sicurezza": "STARTTLS",
    "smtp-smtp_utente": "timone",
    "smtp-smtp_password": "",
    "smtp-smtp_ehlo": "",
    "smtp-smtp_mittente": "timone@example.org",
    "smtp-mittente_nome": "Timone",
}
GOOGLE = {
    "azione": "google",
    "google-gmail_casella": "casella@example.org",
    "google-mittente_nome": "Timone",
}
CLIENT_VERO = httpx.Client


@pytest.fixture(autouse=True)
def _pulito():
    cache.clear()
    gmail._accessi.clear()


@pytest.fixture
def admin(crea_utente, entra):
    return entra(crea_utente("ADMIN"))


@pytest.fixture
def con_mailpit(configura):
    """Anche Google e SMTP sono configurati: è il caso in cui un errore farebbe partire email."""
    return configura(
        email_modo="MAILPIT",
        gmail_casella="casella@example.org",
        gmail_chiave=chiave_finta(),
        smtp_server="smtp.example.org",
        smtp_utente="timone",
        smtp_password="segretissima",
        smtp_mittente="timone@example.org",
        errori_destinatari="errori@example.org",
    )


# --- Invio ----------------------------------------------------------------------------------


@pytest.fixture
def rete(monkeypatch, settings, mailoutbox):
    """Il backend di produzione. Ogni collegamento SMTP si annota, ogni richiesta HTTP fallisce."""
    from config.settings import base

    settings.MAILERS = base.MAILERS
    diario = {"collegamenti": [], "messaggi": [], "guasto": None}

    class Server:
        def __init__(self, host, porta, **opzioni):
            diario["collegamenti"].append((host, porta))
            if diario["guasto"]:
                raise diario["guasto"]

        def sendmail(self, da, a, testo):
            diario["messaggi"].append((da, a, testo))

        def quit(self):
            pass

        # Né cifratura né password: se si chiamano il test deve fallire

    def vietato(*args, **opzioni):
        raise AssertionError("richiesta HTTP con Mailpit attivo")

    monkeypatch.setattr(smtplib, "SMTP", Server)
    monkeypatch.setattr(smtplib, "SMTP_SSL", vietato)
    monkeypatch.setattr(httpx, "Client", vietato)
    monkeypatch.setattr(gmail, "invia", vietato)
    return diario


def solo_mailpit(rete, quante=1):
    assert rete["collegamenti"] == [("mailpit", 1025)] * quante
    assert len(rete["messaggi"]) == quante


def test_ogni_testo_modificabile_va_a_mailpit(rete, con_mailpit):
    modelli = list(testi.modelli())
    assert len(modelli) > 5
    for modello in modelli:
        posta.invia(modello.codice, "capo@example.org", modello.esempi, percorso="/")
    solo_mailpit(rete, len(modelli))


def test_email_dopo_il_commit_va_a_mailpit(rete, con_mailpit, django_capture_on_commit_callbacks):
    modello = next(iter(testi.modelli()))
    with django_capture_on_commit_callbacks(execute=True):
        posta.invia_dopo_il_commit(modello.codice, "capo@example.org", modello.esempi)
    solo_mailpit(rete)


def test_prova_di_invio_va_a_mailpit(rete, con_mailpit, admin):
    contenuto = admin.post(EMAIL, {"azione": "prova"}, follow=True).content.decode()
    assert "mandata a Mailpit" in contenuto
    solo_mailpit(rete)


def test_avviso_degli_errori_va_a_mailpit(rete, con_mailpit):
    gestore = AvvisoErrori()
    gestore._destinatari = configurazione.errori_destinatari()
    gestore.send_mail("Errore 500", "testo")
    solo_mailpit(rete)
    assert rete["messaggi"][0][1] == ["errori@example.org"]


def test_comando_di_prova_e_copia_nascosta_vanno_a_mailpit(rete, con_mailpit):
    call_command("sendtestemail", "capo@example.org")
    EmailMessage("a", "b", "x@example.org", ["a@example.org"], bcc=["b@example.org"]).send()
    solo_mailpit(rete, 2)


def test_mittente_anche_senza_casella(rete, configura):
    configura(email_modo="MAILPIT")
    assert configurazione.posta_configurata() and configurazione.mailpit_attivo()
    assert EmailMessage("a", "b", to=["a@example.org"]).send() == 1
    assert rete["messaggi"][0][0] == configurazione.MITTENTE_DI_PROVA


@pytest.mark.parametrize(
    "guasto", [ConnectionRefusedError("SEGRETO"), smtplib.SMTPServerDisconnected("SEGRETO")]
)
def test_se_mailpit_non_risponde_non_si_ripiega(rete, con_mailpit, admin, guasto):
    rete["guasto"] = guasto
    with pytest.raises(posta_core.MailpitNonRisponde):
        EmailMessage("a", "b", to=["a@example.org"]).send()
    contenuto = admin.post(EMAIL, {"azione": "prova"}, follow=True).content.decode()
    assert "Mailpit non risponde" in contenuto and "SEGRETO" not in contenuto
    assert rete["collegamenti"] == [("mailpit", 1025)] * 2 and not rete["messaggi"]


# --- Scelta del modo ------------------------------------------------------------------------


def test_solo_un_amministratore_sceglie_mailpit(entra, crea_utente, configura):
    configura(email_modo="SMTP")
    assert entra(crea_utente("SEGRETERIA")).post(EMAIL, {"azione": "mailpit"}).status_code == 403
    assert not configurazione.mailpit_attivo()


def test_al_posto_di_un_altro_non_si_sceglie(entra, crea_utente, configura):
    configura(email_modo="SMTP")
    uno, altro = crea_utente("ADMIN"), crea_utente("ADMIN")
    client = entra(uno)
    client.post("/accessi/impersona/", {"user_pk": altro.pk})
    client.post(EMAIL, {"azione": "mailpit"})
    assert not configurazione.mailpit_attivo()


def test_scegliere_mailpit_conserva_il_resto(admin, con_mailpit, configura):
    configura(email_modo="SMTP")
    prima = Configurazione.objects.values().get()
    admin.post(EMAIL, {"azione": "mailpit"})
    assert Configurazione.objects.values().get() == {**prima, "email_modo": "MAILPIT"}
    assert Storico.objects.filter(azione="configurazione.modificata").count() == 1
    contenuto = admin.get(EMAIL).content.decode()
    assert AVVISO in contenuto and RADICE in contenuto and "Le email partono" not in contenuto


@pytest.mark.parametrize(("dati", "modo"), [(SMTP, "SMTP"), (GOOGLE, "GOOGLE")])
def test_tornare_all_invio_vero_chiede_conferma(admin, con_mailpit, dati, modo):
    risposta = admin.post(EMAIL, dati)
    assert risposta.status_code == 200 and "serve la conferma" in risposta.content.decode()
    assert configurazione.mailpit_attivo()
    # Chiave e password erano rimaste: basta la conferma
    assert admin.post(EMAIL, {**dati, f"{dati['azione']}-{CONFERMA}": "on"}).status_code == 302
    assert configurazione.posta().modo == modo
    # E nello storico restano solo i nomi dei campi veri
    assert CONFERMA not in str(Storico.objects.values_list("dettagli", flat=True))


def test_senza_mailpit_nessuna_conferma(admin, con_mailpit, configura):
    configura(email_modo="SMTP")
    assert CONFERMA not in admin.get(EMAIL).content.decode()
    assert admin.post(EMAIL, GOOGLE).status_code == 302


# --- Avviso nella pagina iniziale -------------------------------------------------------------


def test_avviso_a_amministratori_e_segreteria(entra, crea_utente, con_mailpit, configura):
    def pagina(*ruoli):
        return entra(crea_utente(*ruoli)).get("/").content.decode()

    assert AVVISO in pagina("ADMIN") and RADICE in pagina("ADMIN")
    assert AVVISO in pagina("SEGRETERIA") and RADICE not in pagina("SEGRETERIA")
    assert AVVISO not in pagina("IRO") and AVVISO not in pagina()
    assert AVVISO not in Client().get("/").content.decode()
    configura(email_modo="SMTP")
    assert AVVISO not in pagina("ADMIN")


# --- Pagina di Mailpit: permessi ------------------------------------------------------------


@pytest.fixture
def servizio(monkeypatch, con_mailpit):
    """Mailpit simulato: registra le richieste e risponde ciò che dice il test."""
    stato = {"richieste": [], "risposta": lambda r: httpx.Response(200, json={})}

    def rispondi(richiesta):
        stato["richieste"].append(richiesta)
        return stato["risposta"](richiesta)

    def client(**opzioni):
        assert opzioni["trust_env"] is False and opzioni["follow_redirects"] is False
        assert opzioni["timeout"] is not None
        return CLIENT_VERO(transport=httpx.MockTransport(rispondi), **opzioni)

    monkeypatch.setattr(views_mailpit.httpx, "Client", client)
    return stato


INDIRIZZI = ["", "api/v1/messages", f"view/{ID}.html", "dist/app.js"]


@pytest.mark.parametrize("percorso", INDIRIZZI)
def test_pagina_solo_per_amministratori(client, entra, crea_utente, servizio, percorso):
    assert client.get(RADICE + percorso).status_code == 302
    for ruoli in ((), ("SEGRETERIA",), ("IRO",)):
        assert entra(crea_utente(*ruoli)).get(RADICE + percorso).status_code == 403
    assert servizio["richieste"] == []
    assert entra(crea_utente("ADMIN")).get(RADICE + percorso).status_code == 200
    assert len(servizio["richieste"]) == 1


def test_mai_al_posto_di_un_altro_nemmeno_in_lettura(entra, crea_utente, servizio):
    client = entra(crea_utente("ADMIN"))
    client.post("/accessi/impersona/", {"user_pk": crea_utente("ADMIN").pk})
    for percorso in INDIRIZZI:
        assert client.get(RADICE + percorso).status_code == 403
    assert client.delete(RADICE + "api/v1/messages", headers=STESSA).status_code == 403
    assert servizio["richieste"] == []
    for pagina in ("/", EMAIL):
        contenuto = client.get(pagina).content.decode()
        assert AVVISO in contenuto and RADICE not in contenuto


def test_con_un_altro_modo_la_pagina_non_c_e(admin, servizio, configura):
    configura(email_modo="SMTP")
    assert admin.get(RADICE).status_code == 404 and servizio["richieste"] == []


# --- Pagina di Mailpit: che cosa passa --------------------------------------------------------


@pytest.mark.parametrize(
    "percorso",
    [
        "../../../", "..%2f..%2f", "%2e%2e/%2e%2e/", "dist/../api/v1/info", "dist/..%2fapp.js",
        "/api/v1/info", "//evil.example/x", "/evil.example", "http://evil.example/", "http:/evil.example",
        "@evil.example/", "api//v1/info", "api/v1/info/", "api/v1/info%00", "api/v1/info%0d%0aX:1",
        "api/v1/info%0a", "api\\v1\\info", "api/v1/message/..", "api/v1/message/a%2fb",
        "api/v1/tags/..", "api/v1/tags/%2e%2e", "api/v1/info%3fx=1", "api/v1/info%23x",
        # Di Mailpit, ma chiusi: invio, inoltro e richieste dal server verso altri siti
        "proxy", "api/v1/send", "api/v1/chaos", f"api/v1/message/{ID}/release",
        f"api/v1/message/{ID}/link-check", "api/events", "api/v1/",
    ],
)  # fmt: skip
def test_percorsi_non_ammessi(admin, servizio, percorso):
    for metodo in (admin.get, admin.post, admin.put, admin.delete):
        risposta = metodo(RADICE + percorso, headers=STESSA)
        assert risposta.status_code in (404, 405), percorso
    assert servizio["richieste"] == []


def test_indirizzo_fisso_e_niente_intestazioni_di_timone(admin, servizio):
    admin.get(
        RADICE + "api/v1/messages?limit=50&query=a%26b&url=http://evil.example",
        headers={
            "Authorization": "Bearer x", "X-Prova": "1", "X-Forwarded-Host": "evil.example",
            "Referer": "http://testserver/accessi/",
        },
    )  # fmt: skip
    (richiesta,) = servizio["richieste"]
    assert (richiesta.url.scheme, richiesta.url.host, richiesta.url.port) == (
        "http",
        "mailpit",
        8025,
    )
    assert richiesta.url.path == RADICE + "api/v1/messages"
    assert dict(richiesta.url.params) == {"limit": "50", "query": "a&b"}
    assert richiesta.headers["Host"] == "mailpit:8025"
    for nome in (
        "Cookie",
        "Authorization",
        "X-Prova",
        "X-Forwarded-Host",
        "Referer",
        "X-CSRFToken",
    ):
        assert nome not in richiesta.headers
    assert "testserver" not in str(richiesta.headers)


def test_niente_intestazioni_di_mailpit_al_ritorno(admin, servizio):
    servizio["risposta"] = lambda r: httpx.Response(
        200,
        content=b"{}",
        headers={
            "Content-Type": "text/html", "Set-Cookie": "sessionid=x", "Location": "http://evil.example",
            "Access-Control-Allow-Origin": "*", "Content-Security-Policy": "default-src *",
            "Refresh": "0;url=http://evil.example", "Clear-Site-Data": "*", "Link": "<x>",
        },
    )  # fmt: skip
    risposta = admin.get(RADICE + "api/v1/info")
    assert risposta["Content-Type"] == "application/json" and not risposta.cookies
    for nome in ("Location", "Access-Control-Allow-Origin", "Refresh", "Clear-Site-Data", "Link"):
        assert nome not in risposta
    assert "*" not in risposta["Content-Security-Policy"]
    assert risposta["X-Content-Type-Options"] == "nosniff"
    assert "no-store" in risposta["Cache-Control"]


# --- Richieste che modificano -----------------------------------------------------------------


@pytest.mark.parametrize(
    "intestazioni",
    [
        {},
        {"Origin": "null"},
        {"Origin": "https://evil.example"},
        {"Origin": "https://testserver"},  # schema diverso
        {"Origin": "http://testserver.evil.example"},
        {"Origin": "http://testserver", "Sec-Fetch-Site": "cross-site"},
        {"Origin": "http://testserver", "Sec-Fetch-Site": "same-site"},
    ],
)
def test_si_modifica_solo_dalla_stessa_origine(crea_utente, servizio, intestazioni):
    client = Client(enforce_csrf_checks=True)
    client.force_login(crea_utente("ADMIN"), backend="timone.accounts.backends.SestanteBackend")
    indirizzo, corpo = RADICE + "api/v1/messages", json.dumps({"IDs": [ID]})
    opzioni = {"data": corpo, "content_type": "application/json"}
    assert client.delete(indirizzo, headers=intestazioni, **opzioni).status_code == 403
    assert client.put(indirizzo, headers=intestazioni, **opzioni).status_code == 403
    assert servizio["richieste"] == []
    assert client.delete(indirizzo, headers=STESSA, **opzioni).status_code == 200
    (richiesta,) = servizio["richieste"]
    assert richiesta.method == "DELETE" and json.loads(richiesta.content) == {"IDs": [ID]}
    assert "Origin" not in richiesta.headers


@pytest.mark.parametrize(
    "corpo", ["non json", "[1]", '{"a": "' + "x" * 300_000 + '"}', "[" * 99_999]
)
def test_corpo_non_ammesso(admin, servizio, corpo):
    risposta = admin.put(
        RADICE + "api/v1/messages", corpo, content_type="application/json", headers=STESSA
    )
    assert risposta.status_code == 403 and servizio["richieste"] == []


# --- Il contenuto di una email non agisce su Timone -------------------------------------------


def regole(risposta):
    parti = (p.split() for p in risposta["Content-Security-Policy"].split("; "))
    return {nome: valori for nome, *valori in parti}


def test_script_solo_da_mailpit_e_richieste_solo_a_mailpit(admin, servizio):
    for percorso in ("", "search", f"view/{ID}"):
        csp = regole(admin.get(RADICE + percorso))
        base = f"http://testserver{RADICE}"
        assert csp["default-src"] == ["'none'"] and csp["form-action"] == ["'none'"]
        assert csp["script-src"] == [f"{base}dist/"]  # gli allegati stanno sotto api/
        assert csp["connect-src"] == csp["frame-src"] == [base]
        assert csp["frame-ancestors"] == csp["base-uri"] == ["'none'"]


def test_email_html_da_sola_senza_script(admin, servizio):
    servizio["risposta"] = lambda r: httpx.Response(200, html="<script>alert(1)</script>")
    risposta = admin.get(RADICE + f"view/{ID}.html")
    csp = regole(risposta)
    assert "script-src" not in csp and csp["default-src"] == ["'none'"]
    assert not {"allow-scripts", "allow-same-origin", "allow-forms"} & set(csp["sandbox"])
    assert risposta["X-Frame-Options"] == "DENY" and risposta["Referrer-Policy"] == "no-referrer"


@pytest.mark.parametrize(
    "tipo",
    ["text/html", "text/javascript", "image/svg+xml", "application/xml", "application/pdf", ""],
)
def test_allegati_mai_aperti_nel_browser(admin, servizio, tipo):
    servizio["risposta"] = lambda r: httpx.Response(
        200, content=b"x", headers={"Content-Type": tipo}
    )
    risposta = admin.get(RADICE + f"api/v1/message/{ID}/part/1.2")
    assert risposta["Content-Type"] == "application/octet-stream"
    assert risposta["Content-Disposition"] == "attachment" and "sandbox" in regole(risposta)


def test_immagini_e_sorgente(admin, servizio):
    servizio["risposta"] = lambda r: httpx.Response(
        200, content=b"x", headers={"Content-Type": "image/png"}
    )
    immagine = admin.get(RADICE + f"api/v1/message/{ID}/part/2")
    assert immagine["Content-Type"] == "image/png" and "Content-Disposition" not in immagine
    sorgente = admin.get(RADICE + f"api/v1/message/{ID}/raw")
    assert sorgente["Content-Type"].startswith("text/plain")
    assert "allow-scripts" not in regole(sorgente)["sandbox"]
    scaricato = admin.get(RADICE + f"api/v1/message/{ID}/raw?dl=1")
    assert scaricato["Content-Disposition"].startswith("attachment")


def test_deroga_solo_per_la_pagina_di_mailpit(admin, servizio, settings):
    assert settings.SECURE_CSP["style-src"] == ["'self'"]
    for pagina in ("/", EMAIL):
        assert "unsafe-inline" not in admin.get(pagina)["Content-Security-Policy"]


# --- Limiti e guasti ------------------------------------------------------------------------


def guasto(tipo):
    def rispondi(richiesta):
        raise tipo("SEGRETO")

    return rispondi


@pytest.mark.parametrize(
    "risposta",
    [
        guasto(httpx.ConnectError),
        guasto(httpx.ReadTimeout),
        lambda r: httpx.Response(302, headers={"Location": "http://evil.example/"}),
        lambda r: httpx.Response(500, text="SEGRETO"),
        lambda r: httpx.Response(200, content=b"x" * 2000),
    ],
)
def test_mailpit_guasto(admin, servizio, monkeypatch, risposta):
    monkeypatch.setattr(views_mailpit, "RISPOSTA_MASSIMA", 1000)
    servizio["risposta"] = risposta
    dati = admin.get(RADICE + "api/v1/messages")
    assert dati.status_code == 502 and "SEGRETO" not in dati.content.decode()
    pagina = admin.get(RADICE, follow=True)
    assert pagina.redirect_chain == [(EMAIL, 302)]
    assert "Mailpit non risponde" in pagina.content.decode()


def test_troppo_lento(admin, servizio, monkeypatch):
    monkeypatch.setattr(views_mailpit, "ATTESA_TOTALE", -1)
    assert admin.get(RADICE + "api/v1/messages").status_code == 502


def test_errore_di_mailpit_come_testo(admin, servizio):
    servizio["risposta"] = lambda r: httpx.Response(404, html="<script>alert(1)</script>")
    risposta = admin.get(RADICE + f"api/v1/message/{ID}")
    assert risposta.status_code == 404 and risposta["Content-Type"].startswith("text/plain")


def test_servizio_nel_compose(settings):
    testo = (settings.BASE_DIR / "docker-compose.yml").read_text()
    servizio = testo.split("\n  mailpit:\n")[1].split("\n  db:\n")[0]
    assert "axllent/mailpit:v1.35.1" in servizio and f"MP_WEBROOT: {RADICE} " in servizio
    assert 'MP_MAX_MESSAGES: "500"' in servizio and "MP_MAX_AGE: 7d" in servizio
    for vietato in ("ports:", "profiles:", "volumes:", "${"):
        assert vietato not in servizio
