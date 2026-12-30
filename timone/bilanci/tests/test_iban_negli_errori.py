"""Un errore imprevisto non manda l'IBAN per email agli amministratori del server (D-22)."""

import logging

import pytest
from django.core import mail
from django.urls import reverse
from django.utils.log import AdminEmailHandler

from timone.bilanci import transizioni
from timone.eventi import views as eventi

from .conftest import IBAN

pytestmark = pytest.mark.django_db


@pytest.fixture
def email_degli_errori(settings):
    settings.ADMINS = ["tecnico@example.org"]
    gestore = AdminEmailHandler()
    registro = logging.getLogger("django.request")
    registro.addHandler(gestore)
    yield lambda: "\n".join(m.body for m in mail.outbox)
    registro.removeHandler(gestore)


def _guasto(*args, **kwargs):
    raise RuntimeError("guasto di prova")


def test_consuntivo_in_perdita(entra, al_consuntivo, riga, monkeypatch, email_degli_errori):
    evento, utente = al_consuntivo()
    riga(evento, "CONSUNTIVO", utente)
    client = entra(utente)
    client.raise_request_exception = False
    monkeypatch.setattr(transizioni, "invia", _guasto)
    risposta = client.post(
        reverse("bilanci:invia", args=[evento.pk, "consuntivo"]),
        {"iban": IBAN, "intestatario": "Persona Inventata"},
    )
    assert risposta.status_code == 500
    assert "guasto di prova" in email_degli_errori() and IBAN not in email_degli_errori()


def test_iban_della_regione(entra, segreteria, monkeypatch, email_degli_errori):
    client = entra(segreteria)
    client.raise_request_exception = False
    monkeypatch.setattr(eventi, "render", _guasto)
    risposta = client.post(reverse("eventi:impostazioni"), {"iban": f"{IBAN}9"})
    assert risposta.status_code == 500
    assert "guasto di prova" in email_degli_errori() and IBAN not in email_degli_errori()
