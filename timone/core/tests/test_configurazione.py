"""Email e collegamenti configurati dal sito: permessi, segreti, invio e avvisi degli errori."""

import base64
import email
import email.policy
import json
import logging
import smtplib
import socket
import ssl
from urllib.parse import parse_qs

import httpx
import pytest
from django.core import mail
from django.core.cache import cache
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.mail import EmailMessage
from django.db import OperationalError
from django.test import RequestFactory
from django.urls import resolve, reverse
from google.auth import jwt

from timone.core import collegamenti, configurazione, cose_da_fare, gmail, google
from timone.core import mail as posta_core
from timone.core.log import AvvisoErrori
from timone.core.models import Configurazione, Storico

from .chiavi import chiave_finta

pytestmark = pytest.mark.django_db

EMAIL, ELENCO = reverse("core:email"), reverse("core:collegamenti")
CASELLA = "segreteria@example.org"
PASSWORD = "parola-segretissima"
SMTP = {
    "azione": "smtp",
    "smtp-smtp_server": "smtp.example.org",
    "smtp-smtp_porta": "587",
    "smtp-smtp_sicurezza": "STARTTLS",
    "smtp-smtp_utente": "timone",
    "smtp-smtp_password": PASSWORD,
    "smtp-smtp_ehlo": "",
    "smtp-smtp_mittente": "timone@example.org",
    "smtp-mittente_nome": "Timone",
}
VERO = httpx.Client


def pagina(codice):
    return reverse("core:collegamento", args=[codice])


def file_chiave(testo=None):
    return SimpleUploadedFile("chiave.json", (testo or chiave_finta()).encode())


def dati_google(**cambi):
    return {
        "azione": "google",
        "google-gmail_casella": CASELLA,
        "google-mittente_nome": "Timone",
        "google-gmail_chiave": file_chiave(),
        **cambi,
    }


@pytest.fixture(autouse=True)
def _pulito():
    cache.clear()
    gmail._accessi.clear()


@pytest.fixture
def admin(crea_utente, entra):
    return entra(crea_utente("ADMIN"))


@pytest.fixture
def con_smtp(configura):
    return configura(
        email_modo="SMTP",
        smtp_server="smtp.example.org",
        smtp_utente="timone",
        smtp_password=PASSWORD,
        smtp_mittente="timone@example.org",
    )


@pytest.fixture
def con_google(configura):
    return configura(email_modo="GOOGLE", gmail_casella=CASELLA, gmail_chiave=chiave_finta())


@pytest.fixture
def invio_vero(settings, mailoutbox):
    """Il backend di produzione al posto di quello dei test: la rete va simulata."""
    from config.settings import base

    settings.MAILERS = base.MAILERS


# --- Permessi -------------------------------------------------------------------------------


@pytest.mark.parametrize("indirizzo", [EMAIL, ELENCO, pagina("drive"), pagina("newsletter")])
def test_solo_amministratori(client, entra, crea_utente, indirizzo):
    assert client.get(indirizzo).status_code == 302
    for ruoli in ((), ("SEGRETERIA",), ("IRO",)):
        assert entra(crea_utente(*ruoli)).get(indirizzo).status_code == 403
    risposta = entra(crea_utente("ADMIN")).get(indirizzo)
    assert risposta.status_code == 200 and "no-store" in risposta.headers["Cache-Control"]


def test_al_posto_di_un_altro_non_si_modifica(entra, crea_utente, configura):
    configura(onesignal_segreto="x" * 40)
    uno, altro = crea_utente("ADMIN"), crea_utente("ADMIN")
    client = entra(uno)
    client.post("/accessi/impersona/", {"user_pk": altro.pk})
    prima = Configurazione.objects.values().get()
    for indirizzo, dati in (
        (EMAIL, SMTP),
        (EMAIL, {"azione": "prova"}),
        (EMAIL, {"azione": "spegni"}),
        (pagina("newsletter"), {"azione": "genera"}),
        (pagina("newsletter"), {"azione": "togli", "segreto": "onesignal_segreto"}),
        (pagina("errori"), {"errori_destinatari": "x@example.org"}),
    ):
        risposta = client.post(indirizzo, dati, follow=True)
        assert "al posto di un&#x27;altra persona" in risposta.content.decode()
    assert Configurazione.objects.values().get() == prima


# --- Segreti --------------------------------------------------------------------------------


def test_segreti_cifrati_mai_mostrati_ne_nello_storico(admin, caplog):
    caplog.set_level(logging.DEBUG)
    admin.post(EMAIL, SMTP)
    admin.post(EMAIL, dati_google())
    admin.post(pagina("distanze"), {"distanze_chiave": "chiave-distanze"})
    admin.post(pagina("inviti"), {"inviti_token": "gettone-inviti"})
    riga = configurazione.leggi()
    assert configurazione.segreto("smtp_password") == PASSWORD
    assert configurazione.segreto("distanze_chiave") == "chiave-distanze"
    vietati = (PASSWORD, "chiave-distanze", "gettone-inviti", "PRIVATE KEY")
    pagine = [EMAIL, ELENCO, reverse("core:impostazioni"), pagina("distanze"), pagina("inviti")]
    visto = "".join(admin.get(p).content.decode() for p in pagine)
    storico = str(list(Storico.objects.values_list("azione", "descrizione", "dettagli")))
    grezzo = str(Configurazione.objects.values().get())
    for vietato in vietati:
        assert vietato not in visto + storico + grezzo + caplog.text + repr(configurazione.posta())
    for nome in configurazione.SEGRETI:
        if cifrato := getattr(riga, f"{nome}_cifrato"):
            assert cifrato not in visto + storico
    assert "timone-email@progetto-finto.iam.gserviceaccount.com" in visto
    assert "smtp_password" in storico and "smtp.example.org" not in storico


def test_un_errore_nel_modulo_non_ripete_il_segreto(admin):
    contenuto = admin.post(EMAIL, {**SMTP, "smtp-smtp_porta": "99999"}).content.decode()
    assert PASSWORD not in contenuto and not configurazione.posta_configurata()
    contenuto = admin.post(pagina("inviti"), {"inviti_token": "con spazio"}).content.decode()
    assert "con spazio" not in contenuto and not configurazione.segreto("inviti_token")


def test_i_dati_inviati_non_finiscono_nel_rapporto_d_errore(admin, monkeypatch):
    from django.views.debug import ExceptionReporter

    presi = []

    def guasto(self, utente):
        raise RuntimeError("guasto")

    monkeypatch.setattr("timone.core.forms_configurazione.SmtpForm.salva", guasto)
    from django.core.signals import got_request_exception

    def ascolta(sender, request, **kwargs):
        import sys

        presi.append(ExceptionReporter(request, *sys.exc_info()).get_traceback_text())

    got_request_exception.connect(ascolta)
    admin.raise_request_exception = False
    try:
        assert admin.post(EMAIL, SMTP).status_code == 500
    finally:
        got_request_exception.disconnect(ascolta)
    assert "guasto" in presi[0] and PASSWORD not in presi[0]


def test_campo_vuoto_tiene_quello_di_prima_e_il_pulsante_lo_toglie(admin):
    admin.post(pagina("inviti"), {"inviti_token": "gettone"})
    voci = Storico.objects.count()
    admin.post(pagina("inviti"), {"inviti_token": ""})
    assert configurazione.segreto("inviti_token") == "gettone"
    assert Storico.objects.count() == voci  # niente di cambiato, niente da registrare
    admin.post(pagina("inviti"), {"azione": "togli", "segreto": "inviti_token"})
    assert configurazione.segreto("inviti_token") == ""
    voce = Storico.objects.first()
    assert voce.azione == "configurazione.segreto_tolto"
    assert voce.dettagli == {"campi": ["inviti_token"]}


def test_si_tolgono_solo_i_segreti_di_quella_pagina(admin, con_smtp):
    for indirizzo in (pagina("inviti"), pagina("newsletter")):
        for nome in ("smtp_password", "email_modo", ""):
            dati = {"azione": "togli", "segreto": nome}
            assert admin.post(indirizzo, dati).status_code == 404
    assert admin.post(pagina("inviti"), {"azione": "genera"}).status_code == 404
    assert admin.get(pagina("inesistente")).status_code == 404
    assert configurazione.segreto("smtp_password") == PASSWORD


def test_chiave_di_cifratura_cambiata(admin, con_smtp, settings, caplog):
    settings.TIMONE_CHIAVE_CIFRATURA = "un-altra"
    assert configurazione.segreto("smtp_password") == ""
    assert "smtp_password" in caplog.text
    assert "Manca la password" in admin.get(EMAIL).content.decode()
    settings.TIMONE_CHIAVE_CIFRATURA = ""
    assert configurazione.segreto("smtp_password") == ""
    with pytest.raises(ImproperlyConfigured):
        configurazione.imposta_segreto(configurazione.leggi(), "inviti_token", "x")


def test_una_modifica_vale_subito(configura):
    """Lo scheduler resta acceso per settimane: nessuna copia in memoria."""
    assert configurazione.segreto("distanze_chiave") == ""
    configura(distanze_chiave="prima")
    assert configurazione.segreto("distanze_chiave") == "prima"
    configura(distanze_chiave="dopo")
    assert configurazione.segreto("distanze_chiave") == "dopo"


# --- Chiavi degli account di servizio ---------------------------------------------------------


@pytest.mark.parametrize(
    ("testo", "motivo"),
    [
        ("non json", "file JSON"),
        ("[]", "file JSON"),
        ("[" * 100_000, "file JSON"),
        (chiave_finta(type="authorized_user"), "account di servizio"),
        (chiave_finta(token_uri="https://cattivo.example/token"), "non è di Google"),
        (chiave_finta(token_uri="http://oauth2.googleapis.com/token"), "non è di Google"),
        (chiave_finta(token_uri=None), "token_uri"),
        (chiave_finta(client_email="x@example.org"), "Google Cloud"),
        (chiave_finta(client_email=None), "client_email"),
        (chiave_finta(private_key="SEGRETO"), "non si legge"),
        (chiave_finta(private_key={"a": 1}), "private_key"),
    ],
)
def test_chiavi_rifiutate(testo, motivo):
    with pytest.raises(ValidationError, match=motivo) as errore:
        google.leggi_chiave(testo)
    assert "SEGRETO" not in str(errore.value)


def test_della_chiave_si_tiene_solo_il_necessario():
    chiave = google.leggi_chiave(chiave_finta(universe_domain="cattivo.example", altro="x"))
    assert "universe_domain" not in chiave and "altro" not in chiave


def test_il_token_si_chiede_solo_a_google():
    accesso = google.credenziali(chiave_finta(token_uri="https://cattivo.example/"), ["x"])
    assert accesso._token_uri == google.TOKEN_URI


def test_file_troppo_grande(admin):
    risposta = admin.post(EMAIL, dati_google(**{"google-gmail_chiave": file_chiave("x" * 20_000)}))
    assert "troppo grande" in risposta.content.decode()


@pytest.mark.parametrize("primo", ["gmail", "gruppi", "drive"])
@pytest.mark.parametrize("secondo", ["gmail", "gruppi", "drive"])
def test_ogni_collegamento_ha_il_suo_account(admin, primo, secondo):
    def carica(quale):
        if quale == "gmail":
            return admin.post(EMAIL, dati_google())
        dati = {f"{quale}_chiave": file_chiave(), "gruppi_dominio": "example.org"}
        return admin.post(pagina({"gruppi": "mailing-list", "drive": "drive"}[quale]), dati)

    assert carica(primo).status_code == 302
    risposta = carica(secondo)
    if primo == secondo:  # la stessa chiave, ricaricata al suo posto
        assert risposta.status_code == 302
        return
    assert "già usato per un altro collegamento" in risposta.content.decode()
    assert not configurazione.segreto(f"{secondo}_chiave")
    # Tolta dal primo, si può usare nel secondo
    configurazione.togli_segreto(f"{primo}_chiave", utente=None)
    assert carica(secondo).status_code == 302


# --- Server SMTP ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("campo", "valore", "errore"),
    [
        ("smtp_server", "altro.example.org", True),
        ("smtp_utente", "altro", True),
        ("smtp_server", "SMTP.example.org", False),
        ("smtp_porta", "465", False),
        ("mittente_nome", "Segreteria", False),
    ],
)
def test_password_da_reinserire_se_cambia_dove_va(admin, con_smtp, campo, valore, errore):
    dati = {**SMTP, "smtp-smtp_password": "", f"smtp-{campo}": valore}
    risposta = admin.post(EMAIL, dati)
    if errore:
        assert "inserisci di nuovo la password" in risposta.content.decode()
        assert configurazione.posta().server == "smtp.example.org"
        assert configurazione.posta().utente == "timone"
        assert admin.post(EMAIL, {**dati, "smtp-smtp_password": "nuova"}).status_code == 302
        assert configurazione.posta().password == "nuova"
    else:
        assert risposta.status_code == 302
        assert configurazione.posta().password == PASSWORD


def test_togliere_l_utente_toglie_la_password(admin, con_smtp):
    admin.post(EMAIL, {**SMTP, "smtp-smtp_utente": "", "smtp-smtp_password": ""})
    posta = configurazione.posta()
    assert (posta.utente, posta.password) == ("", "")
    assert not configurazione.inserito(configurazione.leggi(), "smtp_password")


@pytest.mark.parametrize(
    "cambi",
    [
        {"smtp-smtp_server": "https://smtp.example.org"},
        {"smtp-smtp_server": "a b"},
        {"smtp-smtp_porta": "0"},
        {"smtp-smtp_ehlo": "x\r\nRCPT"},
        {"smtp-smtp_mittente": "nessuno"},
        {"smtp-mittente_nome": "Timone <x@y>"},
        {"smtp-smtp_utente": ""},
        {"smtp-smtp_password": ""},
    ],
)
def test_valori_smtp_rifiutati(admin, cambi):
    assert admin.post(EMAIL, {**SMTP, **cambi}).status_code == 200
    assert not configurazione.posta_configurata()


def test_senza_protezione_si_avvisa(admin, con_smtp, configura):
    assert "non è protetto" not in admin.get(EMAIL).content.decode()
    configura(smtp_sicurezza="NESSUNA")
    assert "non è protetto" in admin.get(EMAIL).content.decode()


class ServerFinto:
    """Al posto di smtplib.SMTP: registra che cosa riceve."""

    def __init__(self, diario, classe):
        self.diario, self.classe = diario, classe

    def __call__(self, host, porta, **opzioni):
        self.diario.append((self.classe, host, porta, opzioni))
        return self

    def starttls(self, context):
        self.diario.append(("starttls",))

    def login(self, utente, password):
        self.diario.append(("login", utente, password))

    def sendmail(self, da, a, testo):
        self.diario.append(("sendmail", da, a, testo))

    def quit(self):
        pass


@pytest.fixture
def server(monkeypatch, invio_vero):
    diario = []
    monkeypatch.setattr(smtplib, "SMTP", ServerFinto(diario, "SMTP"))
    monkeypatch.setattr(smtplib, "SMTP_SSL", ServerFinto(diario, "SMTP_SSL"))
    return diario


@pytest.mark.parametrize(
    ("sicurezza", "classe", "tls"),
    [("STARTTLS", "SMTP", True), ("SSL", "SMTP_SSL", False), ("NESSUNA", "SMTP", False)],
)
def test_invio_con_smtp(server, con_smtp, configura, sicurezza, classe, tls):
    configura(smtp_sicurezza=sicurezza, smtp_ehlo="timone.example.org", mittente_nome="Però")
    assert EmailMessage("Prova", "Testo", "altro@example.com", ["a@example.org"]).send() == 1
    collegamento, *resto = server
    assert collegamento[:3] == (classe, "smtp.example.org", 587)
    assert collegamento[3]["local_hostname"] == "timone.example.org"
    assert collegamento[3]["timeout"] == posta_core.TEMPO_MASSIMO
    assert (("starttls",) in resto) is tls
    assert ("login", "timone", PASSWORD) in resto
    _, da, a, testo = resto[-1]
    assert (da, a) == ("timone@example.org", ["a@example.org"])
    letto = email.message_from_bytes(testo, policy=email.policy.default)
    assert letto["From"].addresses[0].display_name == "Però"  # sempre il mittente configurato


# --- Google Workspace -----------------------------------------------------------------------


@pytest.fixture
def gmail_finto(monkeypatch, invio_vero):
    """gmail_finto(risposte...) -> elenco delle richieste."""

    def prepara(*risposte, token=(200, {"access_token": "gettone-segreto", "expires_in": 3600})):
        coda, richieste = list(risposte), []

        def rispondi(richiesta):
            richieste.append(richiesta)
            risposta = token if richiesta.url.host == "oauth2.googleapis.com" else coda.pop(0)
            if isinstance(risposta, Exception):
                raise risposta
            return httpx.Response(risposta[0], json=risposta[1])

        monkeypatch.setattr(
            gmail.httpx,
            "Client",
            lambda **k: VERO(**{**k, "transport": httpx.MockTransport(rispondi)}),
        )
        return richieste

    return prepara


def test_invio_con_gmail(gmail_finto, con_google):
    richieste = gmail_finto((200, {"id": "1"}), (200, {"id": "2"}))
    for _ in range(2):
        messaggio = EmailMessage("Perché", "Testo è", to=["a@example.org"], bcc=["b@example.org"])
        assert messaggio.send() == 1
    token, primo, _secondo = richieste  # il token si riusa
    asserzione = parse_qs(token.content.decode())["assertion"][0]
    contenuto = jwt.decode(asserzione, verify=False)
    assert (contenuto["sub"], contenuto["scope"]) == (CASELLA, gmail.AMBITO)
    assert contenuto["aud"] == google.TOKEN_URI
    assert str(primo.url) == gmail.URL and primo.method == "POST"
    assert primo.headers["Authorization"] == "Bearer gettone-segreto"
    grezzo = base64.urlsafe_b64decode(json.loads(primo.content)["raw"])
    letto = email.message_from_bytes(grezzo, policy=email.policy.default)
    assert letto["From"].addresses[0].addr_spec == CASELLA
    assert (letto["Subject"], letto["To"], letto["Bcc"]) == (
        "Perché",
        "a@example.org",
        "b@example.org",
    )
    assert letto.get_content().strip() == "Testo è"


def test_cambiando_casella_il_token_e_nuovo(gmail_finto, con_google, configura):
    richieste = gmail_finto((200, {}), (200, {}))
    EmailMessage("a", "b", to=["a@example.org"]).send()
    configura(gmail_casella="altra@example.org")
    EmailMessage("a", "b", to=["a@example.org"]).send()
    assert [r.url.host for r in richieste].count("oauth2.googleapis.com") == 2


def test_token_revocato_si_richiede_una_volta(gmail_finto, con_google):
    richieste = gmail_finto((401, {}), (200, {}))
    assert EmailMessage("a", "b", to=["a@example.org"]).send() == 1
    assert len(richieste) == 4
    gmail_finto((401, {}), (401, {}))
    with pytest.raises(gmail.ErroreGmail, match="chiave"):
        EmailMessage("a", "b", to=["a@example.org"]).send()


def negato(motivo, stato=403):
    return stato, {"error": {"message": "SEGRETO", "errors": [{"reason": motivo}]}}


@pytest.mark.parametrize(
    ("risposta", "atteso"),
    [
        (negato("accessNotConfigured"), "Gmail API"),
        (negato("userRateLimitExceeded"), "riprova"),
        (negato("domainPolicy"), "delega"),
        ((429, {}), "riprova"),
        ((400, []), "Gmail attivo"),
        (httpx.ConnectError("SEGRETO"), "riprova"),
    ],
)
def test_errori_di_gmail_spiegati(gmail_finto, con_google, admin, risposta, atteso, caplog):
    gmail_finto(risposta)
    contenuto = admin.post(EMAIL, {"azione": "prova"}, follow=True).content.decode()
    assert "non è partita" in contenuto and atteso in contenuto
    assert "SEGRETO" not in contenuto + caplog.text


@pytest.mark.parametrize(
    ("codice", "atteso"),
    [
        ("unauthorized_client", "delega"),
        ("access_denied", "delega"),
        ("invalid_grant", "casella"),
        ("invalid_client", "chiave"),
    ],
)
def test_errori_del_token_spiegati(gmail_finto, con_google, codice, atteso):
    gmail_finto(token=(400, {"error": codice, "error_description": CASELLA}))
    with pytest.raises(gmail.ErroreGmail, match=atteso) as errore:
        EmailMessage("a", "b", to=["a@example.org"]).send()
    assert CASELLA not in posta_core.spiega(errore.value)


# --- Prova e stato --------------------------------------------------------------------------


def test_prova_solo_a_chi_la_chiede_e_non_all_infinito(entra, crea_utente, con_smtp, mailoutbox):
    utente = crea_utente("ADMIN")
    client = entra(utente)
    for _ in range(7):
        risposta = client.post(EMAIL, {"azione": "prova", "email": "x@example.com"}, follow=True)
    assert [m.to for m in mailoutbox] == [[utente.email]] * 5
    assert "molte prove" in risposta.content.decode()


@pytest.mark.parametrize(
    ("errore", "atteso"),
    [
        (smtplib.SMTPAuthenticationError(535, b"SEGRETO"), "utente e password"),
        (smtplib.SMTPNotSupportedError("SEGRETO"), "sicurezza scelta"),
        (smtplib.SMTPSenderRefused(550, b"SEGRETO", "x"), "mittente"),
        (smtplib.SMTPRecipientsRefused({"SEGRETO": (550, b"")}), "destinatario"),
        (smtplib.SMTPServerDisconnected("SEGRETO"), "ha chiuso"),
        (ssl.SSLCertVerificationError("SEGRETO"), "certificato"),
        (ssl.SSLError("SEGRETO"), "sicurezza e porta"),
        (socket.gaierror("SEGRETO"), "non si trova"),
        (TimeoutError("SEGRETO"), "non risponde"),
        (ConnectionRefusedError("SEGRETO"), "rifiuta il collegamento"),
        (RuntimeError("SEGRETO"), "RuntimeError"),
    ],
)
def test_errori_smtp_spiegati_senza_dati(admin, con_smtp, monkeypatch, errore, atteso, caplog):
    def guasto(*args):
        raise errore

    monkeypatch.setattr("timone.core.posta.EmailMessage.send", guasto)
    contenuto = admin.post(EMAIL, {"azione": "prova"}, follow=True).content.decode()
    assert atteso in contenuto and "SEGRETO" not in contenuto + caplog.text


def test_senza_configurazione_non_parte_niente(admin, invio_vero, mailoutbox):
    with pytest.raises(configurazione.PostaNonConfigurata):
        EmailMessage("a", "b", to=["a@example.org"]).send()
    contenuto = admin.get(EMAIL).content.decode()
    assert "Le email non partono" in contenuto and "Invia un'email di prova" not in contenuto
    risposta = admin.post(EMAIL, {"azione": "prova"}, follow=True)
    assert "Prima configura" in risposta.content.decode() and not mailoutbox


def test_cose_da_fare_dell_amministratore(crea_utente, con_smtp, configura):
    admin, segreteria = crea_utente("ADMIN"), crea_utente("SEGRETERIA")

    def avviso(utente):
        return [c for c in cose_da_fare.per(utente) if c.url == EMAIL]

    assert avviso(admin) == []
    configura(email_modo="")
    assert avviso(admin)[0].urgente and avviso(segreteria) == []


def test_spegnere_e_riaccendere(admin, con_smtp):
    admin.post(EMAIL, {"azione": "spegni"})
    assert not configurazione.posta_configurata()
    admin.post(EMAIL, {**SMTP, "smtp-smtp_password": ""})  # la password è rimasta
    assert configurazione.posta().password == PASSWORD


def test_vale_l_ultimo_modo_salvato(admin):
    assert admin.post(EMAIL, dati_google()).status_code == 302
    assert configurazione.posta().modo == "GOOGLE"
    admin.post(EMAIL, SMTP)
    assert configurazione.posta().modo == "SMTP"
    # La chiave c'è già: non serve ricaricarla
    dati = {k: v for k, v in dati_google().items() if k != "google-gmail_chiave"}
    assert admin.post(EMAIL, dati).status_code == 302
    assert configurazione.posta().modo == "GOOGLE"
    admin.post(EMAIL, {"azione": "togli", "segreto": "gmail_chiave"})
    assert not configurazione.posta_configurata()
    assert configurazione.leggi().gmail_account == ""


# --- Collegamenti -----------------------------------------------------------------------------


def test_stato_dei_collegamenti(admin, configura):
    def attivi():
        return {codice for codice, c in collegamenti.COLLEGAMENTI.items() if c.attivo()}

    assert attivi() == set()
    configura(
        gruppi_chiave="x",
        gruppi_proprietario=CASELLA,
        drive_chiave="x",
        drive_condiviso_id="x",
        distanze_chiave="x",
        onesignal_segreto="x" * 32,
        inviti_token="x",
        errori_destinatari=CASELLA,
    )
    assert attivi() == set(collegamenti.COLLEGAMENTI)
    for codice in collegamenti.COLLEGAMENTI:
        assert admin.get(pagina(codice)).status_code == 200


def test_mailing_list(admin):
    dati = {"gruppi_dominio": "Example.org", "gruppi_proprietario": "Segreteria@Example.org"}
    assert admin.post(pagina("mailing-list"), dati).status_code == 302
    assert configurazione.gruppi_dominio() == "example.org"
    assert configurazione.gruppi_proprietario() == CASELLA
    for cambi in ({"gruppi_dominio": "altro.org"}, {"gruppi_dominio": "https://x"}):
        assert admin.post(pagina("mailing-list"), {**dati, **cambi}).status_code == 200


def test_drive_e_valori_non_validi(admin):
    dati = {"drive_condiviso_id": "0AbC-d_9", "drive_chiave": file_chiave()}
    assert admin.post(pagina("drive"), dati).status_code == 302
    assert configurazione.drive_condiviso_id() == "0AbC-d_9"
    dati = {"drive_condiviso_id": "https://drive.google.com/x"}
    assert admin.post(pagina("drive"), dati).status_code == 200


def test_segreto_di_onesignal(admin):
    corto = admin.post(pagina("newsletter"), {"onesignal_segreto": "x" * 31})
    assert "almeno 32" in corto.content.decode() and not configurazione.segreto_onesignal()
    contenuto = admin.post(pagina("newsletter"), {"azione": "genera"}).content.decode()
    segreto = configurazione.segreto_onesignal()
    assert len(segreto) == 64 and segreto in contenuto
    assert segreto not in admin.get(pagina("newsletter")).content.decode()
    assert segreto not in str(list(Storico.objects.values_list("dettagli", flat=True)))
    admin.post(pagina("newsletter"), {"azione": "genera"})
    assert configurazione.segreto_onesignal() != segreto


def test_destinatari_degli_errori(admin):
    dati = {"errori_destinatari": "a@example.org\r\nb@example.org\na@example.org"}
    assert admin.post(pagina("errori"), dati).status_code == 302
    assert configurazione.errori_destinatari() == ["a@example.org", "b@example.org"]
    for testo in ("non-email", "\n".join(f"a{n}@example.org" for n in range(11))):
        assert admin.post(pagina("errori"), {"errori_destinatari": testo}).status_code == 200


# --- Avvisi degli errori ----------------------------------------------------------------------


@pytest.fixture
def errore_500():
    """errore_500(percorso) -> passa al gestore di produzione un errore di quella pagina."""

    def fai(percorso="/", dati=None):
        richiesta = RequestFactory().post(percorso, dati or {})
        richiesta.resolver_match = resolve(percorso)
        record = logging.makeLogRecord(
            {
                "name": "django.request",
                "levelno": logging.ERROR,
                "levelname": "ERROR",
                "msg": "Internal Server Error: %s",
                "args": (percorso,),
                "status_code": 500,
                "request": richiesta,
            }
        )
        AvvisoErrori(reporter_class="timone.core.log.RapportoEssenziale").handle(record)

    return fai


def test_avviso_degli_errori_senza_dati(errore_500, configura, mailoutbox):
    configura(errori_destinatari="a@example.org\nb@example.org")
    iban = "IT60X0542811101000000123456"
    errore_500("/profilo/conferma-email/codice-personale/", {"iban": iban, "password": PASSWORD})
    (messaggio,) = mailoutbox
    testo = messaggio.subject + messaggio.body
    assert messaggio.to == ["a@example.org", "b@example.org"]
    assert "profilo/conferma-email/" in testo and "500" in testo
    for vietato in ("codice-personale", iban, PASSWORD):
        assert vietato not in testo


def test_nessun_destinatario_nessuna_email(errore_500, mailoutbox):
    errore_500()
    assert mailoutbox == []


def test_l_avviso_non_solleva_a_database_spento(errore_500, monkeypatch, caplog, mailoutbox):
    def spento():
        raise OperationalError("password=SEGRETO")

    monkeypatch.setattr(configurazione, "leggi", spento)
    errore_500()
    assert "OperationalError" in caplog.text and "SEGRETO" not in caplog.text
    assert mailoutbox == []


def test_l_avviso_non_segnala_i_propri_errori(errore_500, configura, monkeypatch, caplog):
    configura(errori_destinatari="a@example.org")
    tentativi = []

    def guasto(messaggio):
        tentativi.append(messaggio)
        errore_500()  # un errore mentre si spedisce l'avviso: non deve ricominciare
        raise smtplib.SMTPException("SEGRETO")

    monkeypatch.setattr(mail.EmailMessage, "send", guasto)
    errore_500()
    assert len(tentativi) == 1
    assert "SMTPException" in caplog.text and "SEGRETO" not in caplog.text
    errore_500()  # e la volta dopo riprova
    assert len(tentativi) == 2


def test_avviso_senza_email_configurata(errore_500, configura, invio_vero, caplog):
    configura(errori_destinatari="a@example.org")
    errore_500()
    assert "PostaNonConfigurata" in caplog.text


def test_le_vecchie_variabili_non_si_leggono_piu():
    """Una sola fonte: il database."""
    from django.conf import settings

    radice = settings.BASE_DIR
    vecchie = (
        "GRUPPI_SERVICE_ACCOUNT", "GRUPPI_PROPRIETARIO", "GRUPPI_DOMINIO", "DRIVE_SERVICE_ACCOUNT",
        "DRIVE_CONDIVISO_ID", "OPENROUTESERVICE_API_KEY", "ONESIGNAL_EVENTI_SEGRETO",
        "SESTANTE_INVITI_TOKEN", "EMAIL_HOST", "SERVER_EMAIL", "ADMIN_EMAILS",
    )  # fmt: skip
    file = [
        radice / nome
        for nome in (
            ".env.template", ".env.dev.example", "docker-compose.yml", "scripts/_timone.sh",
            "scripts/installa.sh", "config/settings/base.py", "config/settings/prod.py",
        )
    ]  # fmt: skip
    file += [f for f in (radice / "timone").rglob("*.py") if "tests" not in f.parts]
    for f in file:
        testo = f.read_text()
        assert not [v for v in vecchie if v in testo], f
