"""I numeri in cima a «Eventi e bilanci»: contano solo gli eventi che chi guarda può vedere."""

import datetime

import pytest
from django.urls import reverse

from timone.eventi.models import Evento

from .conftest import OGGI


def url(nome="bilanci:elenco"):
    return reverse(nome)


def pagina(client, **parametri):
    risposta = client.get(url(), parametri)
    assert risposta.status_code == 200
    assert risposta.content.decode().count("<h1") == 1
    return risposta


def numeri(client):
    risposta = pagina(client)
    return {n["etichetta"]: (n["valore"], n["tono"]) for n in risposta.context["numeri"]}


@pytest.fixture
def due_eventi(crea_evento, capocampo):
    """Due eventi di capi diversi, uno con la scadenza del preventivo passata."""
    primo, secondo = capocampo(), capocampo()
    evento = crea_evento(primo)
    crea_evento(secondo, titolo="Altro campo")
    Evento.objects.filter(pk=evento.pk).update(
        scadenza_preventivo=OGGI - datetime.timedelta(days=1)
    )
    return primo, secondo


def test_un_capo_conta_solo_i_propri(due_eventi, entra):
    primo, secondo = due_eventi

    assert numeri(entra(primo)) == {
        "Evento in ritardo": (1, "urgente"),
        "Preventivo da compilare": (1, ""),
        "Consuntivi da compilare": (0, ""),
    }
    assert numeri(entra(secondo))["Eventi in ritardo"] == (0, "")


def test_la_segreteria_conta_anche_da_convalidare(due_eventi, segreteria, entra):
    Evento.objects.filter(titolo="Altro campo").update(convalidato=False)

    trovati = numeri(entra(segreteria))

    assert trovati["Evento da convalidare"] == (1, "")
    assert trovati["Preventivi da compilare"] == (2, "")


def test_il_numero_porta_alla_pagina_filtrata(due_eventi, segreteria, entra):
    client = entra(segreteria)
    for numero in pagina(client).context["numeri"]:
        if numero["url"].startswith(url() + "?"):
            assert len(client.get(numero["url"]).context["voci"]) == numero["valore"]


def test_elenco_vuoto(segreteria, entra):
    client = entra(segreteria)
    assert "ancora nessun evento" in pagina(client).content.decode()
    corpo = pagina(client, cerca="niente").content.decode()
    assert "Nessun evento trovato." in corpo and "Mostra tutti" in corpo


@pytest.mark.parametrize(
    ("nome", "testo"),
    [
        ("eventi:da_convalidare", "Nessun evento da convalidare."),
        ("eventi:deleghe", "Nessuna delega da sistemare."),
        ("bilanci:statistiche", "Nessun consuntivo inviato."),
        ("eventi:tipi", "Nessun tipo."),
    ],
)
def test_pagine_vuote(segreteria, entra, nome, testo):
    corpo = entra(segreteria).get(url(nome)).content.decode()
    assert testo in corpo and "timone-vuoto" in corpo and corpo.count("<h1") == 1
