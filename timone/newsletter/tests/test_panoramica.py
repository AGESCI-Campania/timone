"""I numeri in cima alla newsletter, e quanto ne vede la redazione."""

import pytest
from django.urls import reverse

from timone.newsletter.models import AppOneSignal, Iscritto

pytestmark = pytest.mark.django_db


def url(nome="panoramica"):
    return reverse(f"newsletter:{nome}")


def numeri(client):
    risposta = client.get(url())
    assert risposta.status_code == 200
    assert risposta.content.decode().count("<h1") == 1
    return {n["etichetta"]: (n["valore"], n["url"], n["tono"]) for n in risposta.context["numeri"]}


def iscrivi(app, quanti):
    for n in range(quanti):
        Iscritto.objects.create(
            app=app, email=f"persona{n}@example.org", stato=Iscritto.Stato.PRESENTE
        )


def test_capi_e_rover_restano_separati(crea_app, crea_utente, segretaria, entra):
    iscrivi(crea_app(), 6)
    iscrivi(crea_app("RS"), 2)

    redazione = numeri(entra(crea_utente("REDAZIONE_NEWSLETTER")))
    assert redazione["Capi iscritti"][0] == "6"
    assert redazione["Iscritti fra Rover e Scolte"][0] == "meno di 5"
    assert numeri(entra(segretaria))["Iscritti fra Rover e Scolte"][0] == "2"


def test_app_da_controllare(app, crea_utente, segretaria, entra):
    AppOneSignal.objects.filter(pk=app.pk).update(da_confermare=True, problema="Fermo.")
    pagina = reverse("newsletter:app", args=[app.pk])

    assert numeri(entra(segretaria))["App da controllare"] == (1, pagina, "urgente")
    # La redazione non può intervenire: né urgenza né collegamento
    redazione = numeri(entra(crea_utente("REDAZIONE_NEWSLETTER")))
    assert redazione["App da controllare"] == (1, "", "")


def test_chi_non_gestisce_i_pubblici_non_vede_niente(app, crea_utente, entra):
    assert entra(crea_utente("IRO")).get(url()).status_code == 403


@pytest.mark.parametrize(
    ("nome", "testo"),
    [
        ("panoramica", "nessuna app di OneSignal"),
        ("segmenti", "nessuna app di OneSignal"),
        ("statistiche", "ancora nessun invio"),
        ("elenco_app", "nessuna app."),
    ],
)
def test_pagine_vuote(amministratore, entra, nome, testo):
    corpo = entra(amministratore).get(url(nome)).content.decode()
    assert testo in corpo and "timone-vuoto" in corpo and corpo.count("<h1") == 1


def test_l_etichetta_non_dice_che_e_uno_solo(crea_app, crea_utente, segretaria, entra):
    iscrivi(crea_app("RS"), 1)
    redazione = numeri(entra(crea_utente("REDAZIONE_NEWSLETTER")))
    assert redazione["Iscritti fra Rover e Scolte"][0] == "meno di 5"
    assert numeri(entra(segretaria))["Iscritto fra Rover e Scolte"][0] == "1"
