"""Copie su Drive, con un Drive finto: nessuna chiamata vera."""

import datetime
import json
import re

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from django.db import connection
from django.urls import reverse
from django.utils import timezone

from timone.note_spese import anticipi, copie, drive
from timone.note_spese.models import CopiaDrive, NotaSpese

VERO = httpx.Client


class DriveFinto:
    """Tiene cartelle e file in memoria; `guasti` risponde con quegli errori, uno per chiamata."""

    def __init__(self) -> None:
        self.cose: dict[str, dict] = {}
        self.contenuti: dict[str, bytes] = {}
        self.guasti: list[httpx.Response] = []
        self.chiamate: list[tuple[str, str]] = []
        self.in_transazione: list[bool] = []
        self.n = 0
        self.perdi_risposta = False

    def __call__(self, r: httpx.Request) -> httpx.Response:
        self.in_transazione.append(connection.in_atomic_block)
        percorso = r.url.path
        if r.url.host == "oauth2.googleapis.com":
            return httpx.Response(200, json={"access_token": "gettone", "expires_in": 3600})
        self.chiamate.append((r.method, percorso))
        if self.guasti:
            return self.guasti.pop(0)
        if percorso.endswith("/generateIds"):
            self.n += 1
            return httpx.Response(200, json={"ids": [f"id{self.n}"]})
        assert r.url.params.get("supportsAllDrives") == "true" or r.method == "PUT"
        if r.method == "PUT":
            pk = r.url.params["sessione"]
            nuovo = json.loads(r.url.params["dati"])
            if nuovo:
                self.cose[pk] = nuovo
            self.contenuti[pk] = r.content
            if self.perdi_risposta:
                self.perdi_risposta = False
                raise httpx.ReadTimeout("perso")
            return httpx.Response(200, json={"id": pk})
        pk = percorso.rsplit("/", 1)[-1]
        if r.method == "POST":
            dati = json.loads(r.content)
            if dati["id"] in self.cose:
                return httpx.Response(409, json={})
            if "/upload/" not in percorso:
                self.cose[dati["id"]] = dati
                return httpx.Response(200, json={"id": dati["id"]})
            pk = dati["id"]
        elif pk not in self.cose:
            return httpx.Response(404, json={})
        if r.method == "GET":
            return httpx.Response(200, json={"id": pk, "trashed": False})
        if r.method == "DELETE":
            del self.cose[pk]
            return httpx.Response(204)
        dati = json.loads(r.content)
        sessione = httpx.URL(
            "https://www.googleapis.com/upload/x", params={"sessione": pk, "dati": json.dumps(dati)}
        )
        return httpx.Response(200, headers={"Location": str(sessione)})

    def percorsi(self) -> set[str]:
        def percorso(pk: str) -> str:
            cosa = self.cose.get(pk)
            return f"{percorso(cosa['parents'][0])}/{cosa['name']}" if cosa else ""

        return {percorso(pk) for pk in self.cose}


@pytest.fixture(scope="module")
def chiave() -> str:
    privata = rsa.generate_private_key(public_exponent=65537, key_size=2048).private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    return json.dumps(
        {
            "type": "service_account",
            "client_email": "prova@example.org",
            "private_key": privata.decode(),
            "token_uri": "https://oauth2.googleapis.com/token",
        }
    )


@pytest.fixture
def finto(monkeypatch, settings, chiave):
    settings.DRIVE_SERVICE_ACCOUNT_JSON = chiave
    settings.DRIVE_CONDIVISO_ID = "radice"
    servizio = DriveFinto()
    monkeypatch.setattr(
        drive.httpx,
        "Client",
        lambda **k: VERO(**{**k, "transport": httpx.MockTransport(servizio)}),
    )
    return servizio


@pytest.fixture
def pagata(crea_nota, capo, porta, nomina):
    return porta(crea_nota(capo), capo, "LIQUIDATA", nomina("IRO", "F"))


def _fra(monkeypatch, **quanto):
    dopo = timezone.now() + datetime.timedelta(**quanto)
    monkeypatch.setattr(timezone, "now", lambda: dopo)


def test_spento_la_coda_si_riempie_e_basta(pagata):
    assert not drive.configurato()
    assert copie.copie_su_drive() == 0
    copia = CopiaDrive.objects.get()
    assert (copia.stato, copia.tentativi, copia.numero) == ("DA_FARE", 0, pagata.numero)


def test_solo_le_note_pagate(crea_nota, capo, porta, nomina):
    porta(crea_nota(capo), capo, "AUTORIZZATA", nomina("IRO", "F"))
    assert not CopiaDrive.objects.exists()


def test_cartelle_e_nomi_senza_persone(finto, pagata, capo, anno_corrente):
    assert copie.copie_su_drive() == 1
    percorsi = finto.percorsi()
    numero = pagata.numero.replace("/", "-")
    cartella = f"/{anno_corrente - 1}-{anno_corrente % 100:02d}/C1 Centro uno/{numero}"
    assert cartella in percorsi and len(percorsi) == 5
    file = {p.removeprefix(cartella + "/") for p in percorsi if p.startswith(cartella + "/")}
    assert "giustificativo-01.pdf" in file and any(numero in f for f in file)
    tutto = " ".join(percorsi)
    for vietato in (capo.capo.nome, capo.capo.cognome, "scontrino"):
        assert vietato not in tutto
    assert all(c.startswith(b"%PDF") for c in finto.contenuti.values())
    assert copie.copie_su_drive() == 0  # niente da rifare


@pytest.mark.django_db(transaction=True)
def test_la_rete_sta_fuori_dalle_transazioni(finto, pagata):
    assert not finto.chiamate  # il pagamento non aspetta Drive
    assert copie.copie_su_drive() == 1
    assert finto.in_transazione and not any(finto.in_transazione)


def test_risposta_persa_nessun_doppione(finto, pagata, monkeypatch):
    finto.perdi_risposta = True
    assert copie.copie_su_drive() == 0
    copia = CopiaDrive.objects.get()
    assert copia.stato == "DA_FARE" and copia.errore and copia.tentativi == 1
    assert copie.copie_su_drive() == 0  # non subito
    _fra(monkeypatch, minutes=11)
    assert copie.copie_su_drive() == 1
    assert len(finto.percorsi()) == len(finto.cose) == 5
    copia.refresh_from_db()
    assert (copia.stato, copia.errore, copia.tentativi) == ("FATTA", "", 0)


@pytest.mark.parametrize(
    ("stato", "motivo", "atteso"),
    [
        (403, "insufficientFilePermissions", "Gestore"),
        (403, "accessNotConfigured", "Google Drive API"),
        (403, "userRateLimitExceeded", "non risponde"),
        (500, "", "non risponde"),
        (404, "notFound", "non c'è più"),
    ],
)
def test_errori_spiegati_senza_dettagli(finto, pagata, stato, motivo, atteso, caplog):
    corpo = {"error": {"message": "SEGRETO", "errors": [{"reason": motivo}]}}
    finto.guasti = [httpx.Response(stato, json=corpo)]
    copie.copie_su_drive()
    errore = CopiaDrive.objects.get().errore
    assert atteso in errore and "SEGRETO" not in errore + caplog.text


def test_chiave_sbagliata(finto, pagata, settings):
    settings.DRIVE_SERVICE_ACCOUNT_JSON = "{}"
    copie.copie_su_drive()
    assert "credenziali" in CopiaDrive.objects.get().errore


def test_il_token_va_solo_a_google(finto, pagata, monkeypatch):
    vero = DriveFinto.__call__

    def altrove(self, r):
        risposta = vero(self, r)
        if "Location" in risposta.headers:
            risposta.headers["Location"] = "https://example.org/x"
        assert r.url.host != "example.org"
        return risposta

    monkeypatch.setattr(DriveFinto, "__call__", altrove)
    assert copie.copie_su_drive() == 0


def test_cartella_tolta_a_mano_si_rifa(finto, crea_nota, capo, porta, nomina):
    iro = nomina("IRO", "F")
    porta(crea_nota(capo), capo, "LIQUIDATA", iro)
    copie.copie_su_drive()
    finto.cose.clear()
    porta(crea_nota(capo), capo, "LIQUIDATA", iro)
    assert copie.copie_su_drive() == 1
    assert len(finto.percorsi()) == 5


def test_la_restituzione_aggiorna_il_pdf(
    finto, crea_nota, crea_anticipo, capo, porta, nomina, segreteria
):
    iro = nomina("IRO", "F")
    a = crea_anticipo(capo, "EROGATO", firma=iro)
    porta(crea_nota(capo), capo, "LIQUIDATA", iro)
    copie.copie_su_drive()
    prima = set(finto.cose)
    a.refresh_from_db()
    anticipi.registra_restituzione(a, segreteria, data=timezone.localdate(), riferimento="CRO R")
    assert copie.copie_su_drive() == 1
    assert set(finto.cose) == prima  # stesso file, contenuto nuovo
    assert any(m == "PATCH" for m, _ in finto.chiamate)


def test_cancellazione_alla_scadenza(finto, pagata):
    copie.copie_su_drive()
    copie.cancella_copia(pagata)
    copie.cancella_copia(pagata)
    assert copie.copie_su_drive() == 1
    copia = CopiaDrive.objects.get()
    assert (copia.stato, copia.cartella, copia.file) == ("CANCELLATA", "", {})
    assert not [p for p in finto.percorsi() if re.search(r"\d{4}-\d{4}", p)]
    copie.accoda(NotaSpese.objects.get())  # una copia cancellata non rinasce
    assert copie.copie_su_drive() == 0


def test_cancellazione_mentre_si_copia(finto, pagata, monkeypatch):
    """La richiesta arrivata durante la copia vince: la copia non risulta «fatta»."""
    vera = copie._copia

    def copia(client, riga):
        vera(client, riga)
        monkeypatch.setattr(copie, "_copia", vera)
        copie.cancella_copia(pagata)

    monkeypatch.setattr(copie, "_copia", copia)
    copie.copie_su_drive()
    assert CopiaDrive.objects.get().stato == "CANCELLATA"
    assert not [p for p in finto.percorsi() if re.search(r"\d{4}-\d{4}", p)]


def test_cancellare_una_copia_mai_fatta_con_drive_spento(pagata):
    copie.cancella_copia(pagata)
    assert CopiaDrive.objects.get().stato == "CANCELLATA"


def test_la_segreteria_vede_e_riprova(finto, pagata, segreteria, capo, entra):
    finto.guasti = [httpx.Response(500, json={})]
    copie.copie_su_drive()
    url = reverse("note_spese:copie")
    assert entra(capo).get(url).status_code == 403
    client = entra(segreteria)
    pagina = client.get(url).content.decode()
    assert pagata.numero in pagina and "non risponde" in pagina
    client.post(url)
    assert copie.copie_su_drive() == 1
