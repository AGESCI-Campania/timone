import io
import json
import logging
import logging.config
import logging.handlers
import re
import sys

import pytest
from django.conf import settings
from django.contrib.staticfiles import finders
from django.core import mail
from django.core.files.storage import storages
from django.core.management import call_command
from django.db import DatabaseError, IntegrityError, connection
from django.test import RequestFactory, override_settings
from django.urls import path, reverse

from timone.core import errori
from timone.core.log import DIMENSIONE_MASSIMA, FiltroSegreti, configurazione, ruota_log
from timone.core.management.commands import dati_iniziali, scheduler
from timone.core.models import Manutenzione
from timone.core.rete import ip_client
from timone.core.storage import StoragePrivato


def _esplode(request):
    raise RuntimeError("prova")


urlpatterns = [path("esplode/", _esplode)]
handler500 = "timone.core.errori.errore_interno"


def test_healthz(client, db):
    risposta = client.get("/healthz/")
    assert (risposta.status_code, risposta.content) == (200, b"ok")


def test_healthz_fallisce_senza_database(client, db, monkeypatch):
    def rotto(*args, **kwargs):
        raise DatabaseError("fermo")

    with monkeypatch.context() as m, pytest.raises(DatabaseError):
        m.setattr(connection, "cursor", rotto)
        client.get("/healthz/")


# --- CSP ---------------------------------------------------------------------------------


def test_csp_senza_eval_blob_e_inline(client, db):
    csp = client.get("/").headers["Content-Security-Policy"]
    for vietato in ("unsafe-eval", "blob:", "unsafe-inline"):
        assert vietato not in csp


def test_csp_ammette_i_moduli_verso_sestante(client, db):
    regole = client.get("/").headers["Content-Security-Policy"].split("; ")
    moduli = next(r for r in regole if r.startswith("form-action"))
    assert moduli == f"form-action 'self' {settings.SESTANTE_ORIGINE}"


@pytest.mark.parametrize("pagina", ["/", "/accounts/login/", "/accesso-emergenza/"])
def test_la_pagina_non_carica_nulla_da_altri_siti(client, db, pagina):
    """Script, stili, font e immagini arrivano da qui: la CSP non ammette altro."""
    html = client.get(pagina).content.decode()
    risorse = re.findall(r'<(?:script|img)[^>]*\ssrc="([^"]+)"', html)
    risorse += [
        re.search(r'href="([^"]+)"', tag)[1]
        for tag in re.findall(r"<link[^>]+>", html)
        if "canonical" not in tag
    ]
    assert any("bootstrap" in url for url in risorse)
    assert [url for url in risorse if not url.startswith("/") or url.startswith("//")] == []
    for regola in ("script-src", "style-src", "font-src"):
        assert settings.SECURE_CSP[regola] == ["'self'"]
    assert not re.search(r"<script(?![^>]*\ssrc=)|<style|\sstyle=|\son[a-z]+=", html)


# --- Pagine d'errore ---------------------------------------------------------------------


def test_404_statica(client, db):
    risposta = client.get("/non-esiste/")
    assert risposta.status_code == 404
    assert "Pagina non trovata" in risposta.content.decode()
    csp = risposta.headers["Content-Security-Policy"]
    assert "style-src 'unsafe-inline'" in csp and "script-src" not in csp


@override_settings(ROOT_URLCONF="timone.core.tests.test_core")
def test_500_statica(client, db):
    client.raise_request_exception = False
    risposta = client.get("/esplode/")
    assert risposta.status_code == 500
    assert "Qualcosa non ha funzionato" in risposta.content.decode()


def test_errori_senza_database(rf: RequestFactory):
    # Nessuna fixture db: una query farebbe fallire il test
    richiesta = rf.get("/")
    for risposta, stato in (
        (errori.accesso_negato(richiesta, Exception()), 403),
        (errori.csrf_non_valido(richiesta), 403),
        (errori.pagina_non_trovata(richiesta, Exception()), 404),
        (errori.errore_interno(richiesta), 500),
        (errori.troppi_tentativi(richiesta), 429),
    ):
        assert risposta.status_code == stato
        assert b"<style>" in risposta.content


# --- Manutenzione ------------------------------------------------------------------------


def _manutenzione(*argomenti: str) -> str:
    uscita = io.StringIO()
    call_command("manutenzione", *argomenti, stdout=uscita)
    return uscita.getvalue().split()[-1]


def test_manutenzione(client, db):
    assert _manutenzione("stato") == "disattiva"
    assert _manutenzione("attiva", "--messaggio", "Torniamo <presto>") == "attiva"
    risposta = client.get("/")
    assert risposta.status_code == 503
    assert risposta.headers["Retry-After"] == "120"
    assert "Torniamo &lt;presto&gt;" in risposta.content.decode()
    assert '<a class="riprova" href="">Riprova ora</a>' in risposta.content.decode()
    assert "script-src 'self'" in risposta.headers["Content-Security-Policy"]
    assert client.get("/healthz/").status_code == 200
    assert _manutenzione("disattiva") == "disattiva"
    assert client.get("/").status_code == 200


def test_le_pagine_di_attesa_si_possono_riprovare(client, db):
    nginx = settings.BASE_DIR / "deploy" / "nginx"
    script = settings.BASE_DIR / "static" / "timone" / "js" / "riprova.js"
    assert (nginx / "riprova.js").read_text() == script.read_text()
    bottone = '<a class="riprova" href="">Riprova ora</a>'
    assert bottone in (nginx / "manutenzione.html").read_text()
    assert bottone in client.get(reverse("senza_rete")).content.decode()


def test_manutenzione_riga_unica(db):
    with pytest.raises(IntegrityError):
        Manutenzione.objects.create(pk=2)


@pytest.fixture
def gestore_email(tmp_path, configura):
    """Il gestore `mail_admins` costruito dalla configurazione di produzione, senza attivarla."""
    configura(errori_destinatari="admin@example.org")
    configuratore = logging.config.DictConfigurator(configurazione(tmp_path))
    filtri = configuratore.config["filters"]
    for nome in list(filtri):
        filtri[nome] = configuratore.configure_filter(filtri[nome])
    return configuratore.configure_handler(configuratore.config["handlers"]["mail_admins"])


def _record(rf, stato: int, errore: Exception | None = None) -> logging.LogRecord:
    exc_info = None
    if errore is not None:
        try:
            raise errore
        except Exception:
            exc_info = sys.exc_info()
    record = logging.LogRecord("django.request", logging.ERROR, "", 0, "Errore: /", (), exc_info)
    record.status_code = stato
    record.request = rf.post("/", {"password": "segretissima"})
    return record


def test_le_503_non_mandano_email(rf, gestore_email):
    gestore_email.handle(_record(rf, 503))
    assert mail.outbox == []


def test_le_email_di_errore_non_contengono_segreti(rf, settings, gestore_email):
    settings.TIMONE_CHIAVE_CIFRATURA = "chiave-degli-iban"
    gestore_email.handle(_record(rf, 500, ValueError("persona@example.org")))
    testo = mail.outbox[0].subject + mail.outbox[0].body
    assert "ValueError" in testo and "test_core.py" in testo
    for segreto in ("chiave-degli-iban", "segretissima", "persona@example.org", "SECRET_KEY"):
        assert segreto not in testo
    assert "chiave-degli-iban" not in str(FiltroSegreti().get_safe_settings())


def test_rotazione_del_log(settings, tmp_path):
    settings.LOG_DIR = tmp_path
    gestore = logging.handlers.WatchedFileHandler(tmp_path / "timone.log")
    for giro in range(8):
        gestore.emit(logging.LogRecord("x", 20, "", 0, f"{giro}" * DIMENSIONE_MASSIMA, (), None))
        ruota_log()
    gestore.close()
    assert sorted(p.name for p in tmp_path.iterdir()) == [f"timone.log.{n}" for n in range(1, 6)]
    assert (tmp_path / "timone.log.1").read_text().startswith("7")


# --- PWA ---------------------------------------------------------------------------------


def test_manifest_e_service_worker(client, db):
    manifest = client.get("/manifest.webmanifest")
    assert manifest.headers["Content-Type"] == "application/manifest+json"
    icone = json.loads(manifest.content)["icons"]
    assert {(i["sizes"], i["purpose"]) for i in icone} == {
        (lato, scopo) for lato in ("192x192", "512x512") for scopo in ("any", "maskable")
    }
    sw = client.get("/sw.js")
    assert sw.headers["Content-Type"].startswith("text/javascript")
    assert "/senza-rete/" in sw.content.decode()
    assert client.get("/senza-rete/").status_code == 200


def test_icone_presenti(client, db):
    html = client.get("/").content.decode()
    percorsi = [i["src"] for i in json.loads(client.get("/manifest.webmanifest").content)["icons"]]
    percorsi += re.findall(r'<link rel="(?:apple-touch-)?icon"[^>]*href="([^"]+)"', html)
    percorsi.append(client.get("/favicon.ico").headers["Location"])
    percorsi.append("/static/timone/img/pwa/icona-sestante.png")  # indirizzo usato da Sestante
    assert len(percorsi) == 10
    for percorso in percorsi:
        assert percorso.startswith("/static/timone/img/pwa/")
        assert finders.find(percorso.removeprefix("/static/")), percorso


def test_stesso_colore_nel_sito_e_nelle_pagine_statiche(client, db):
    assert 'data-branca="generico2"' in client.get("/").content.decode()
    assert json.loads(client.get("/manifest.webmanifest").content)["theme_color"] == "#462d7b"
    for pagina in ("/non-esiste/", "/senza-rete/"):
        assert "#462d7b" in client.get(pagina).content.decode()


# --- Rete, storage, scheduler ------------------------------------------------------------


@pytest.mark.parametrize(
    ("inoltrato", "atteso"),
    [
        ("203.0.113.7, 172.18.0.2", "203.0.113.7"),
        ("1.1.1.1, 203.0.113.7, 172.18.0.2", "203.0.113.7"),  # il primo lo ha scritto il client
        ("172.18.0.2", "172.18.0.2"),
        ("", "10.0.0.1"),
    ],
)
def test_ip_client_dietro_proxy(rf, settings, inoltrato, atteso):
    settings.DIETRO_PROXY = True
    richiesta = rf.get("/", REMOTE_ADDR="10.0.0.1", HTTP_X_FORWARDED_FOR=inoltrato)
    assert ip_client(richiesta) == atteso


def test_ip_client_senza_proxy_ignora_l_header(rf, settings):
    settings.DIETRO_PROXY = False
    richiesta = rf.get("/", REMOTE_ADDR="10.0.0.1", HTTP_X_FORWARDED_FOR="1.1.1.1, 2.2.2.2")
    assert ip_client(richiesta) == "10.0.0.1"


def test_file_privati_senza_url(tmp_path):
    with pytest.raises(NotImplementedError):
        StoragePrivato(location=tmp_path).url("ricevuta.pdf")
    assert storages["default"] is not None


def test_scheduler_un_lavoro_rotto_non_ferma_gli_altri(db, settings, tmp_path, monkeypatch):
    settings.SCHEDULER_BATTITO = tmp_path / "battito"
    eseguiti = []

    def rotto():
        raise RuntimeError("prova")

    monkeypatch.setattr(scheduler, "LAVORI", [rotto, lambda: eseguiti.append(1)])
    call_command("scheduler", "--una-volta")
    assert eseguiti == [1]
    assert settings.SCHEDULER_BATTITO.exists()


def test_dati_iniziali_esegue_i_caricamenti(db, monkeypatch):
    eseguiti = []
    monkeypatch.setattr(dati_iniziali, "CARICAMENTI", [lambda: eseguiti.append(1)])
    call_command("dati_iniziali", stdout=io.StringIO())
    assert eseguiti == [1]
