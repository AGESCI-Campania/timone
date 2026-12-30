"""Zone, nomi equivalenti e gruppi (D-13)."""

import pytest
from django.urls import reverse

from timone.core import storico
from timone.organizzazione import services
from timone.organizzazione.models import Gruppo, Zona

pytestmark = pytest.mark.django_db


@pytest.fixture
def hirpinia():
    return services.crea_zona("ZONA HIRPINIA", None)


def test_nomi_unici_senza_maiuscole_ne_accenti(hirpinia):
    services.aggiungi_alias(hirpinia, "Avellìno", None)
    for nome in ("zona  hirpinia", "AVELLINO", "avellino"):
        assert services.zona_dal_nome(nome) == hirpinia
        with pytest.raises(services.StrutturaNonValida, match="indica già"):
            services.crea_zona(nome, None)
    assert services.zona_dal_nome("HIRPINIA") is None  # mai per somiglianza


def test_rinominare_conserva_il_nome_di_prima(hirpinia):
    services.modifica_zona(hirpinia, "Hirpinia", True, None)
    assert services.zona_dal_nome("ZONA HIRPINIA") == hirpinia
    services.modifica_zona(hirpinia, "Zona Hirpinia", True, None)
    hirpinia.refresh_from_db()
    assert hirpinia.nome == "Zona Hirpinia"
    assert [a.nome for a in hirpinia.alias.all()] == ["HIRPINIA"]
    altra = services.crea_zona("ZONA NAPOLI", None)
    with pytest.raises(services.StrutturaNonValida):
        services.modifica_zona(altra, "hirpinia", True, None)


def test_unire_due_zone(hirpinia):
    doppia = services.crea_zona("HIRPINIA", None)
    gruppo = Gruppo.objects.create(ordinale="E1", nome="AVELLINO 1", zona=doppia)
    services.unisci_zone(doppia, hirpinia, None)
    gruppo.refresh_from_db()
    assert gruppo.zona == hirpinia and services.zona_dal_nome("HIRPINIA") == hirpinia
    assert Zona.objects.count() == 1
    with pytest.raises(services.StrutturaNonValida):
        services.unisci_zone(hirpinia, hirpinia, None)


def test_dalle_pagine(crea_utente, entra, hirpinia):
    segretaria = crea_utente("SEGRETERIA")
    client = entra(segretaria)
    scheda = reverse("organizzazione:zona", args=[hirpinia.pk])
    client.post(reverse("organizzazione:aggiungi_nome", args=[hirpinia.pk]), {"nome": "Irpinia"})
    alias = hirpinia.alias.get()
    assert alias.nome == "IRPINIA" and "IRPINIA" in client.get(scheda).content.decode()
    client.post(reverse("organizzazione:togli_nome", args=[alias.pk]))
    assert not hirpinia.alias.exists()
    assert storico.di(hirpinia).filter(utente=segretaria).count() == 2
    risposta = client.post(scheda, {"nome": "Zona Prova", "attiva": "on"})
    assert "indica già" in risposta.content.decode()
    client.post(scheda, {"nome": "Hirpinia"})
    hirpinia.refresh_from_db()
    assert (hirpinia.nome, hirpinia.attiva) == ("Hirpinia", False)
    client.post(reverse("organizzazione:zone"), {"nome": "Nuova"})
    nuova = Zona.objects.get(nome="Nuova")
    client.post(reverse("organizzazione:unisci", args=[nuova.pk]), {"zona": hirpinia.pk})
    assert not Zona.objects.filter(nome="Nuova").exists()


def test_gruppi(crea_utente, entra, hirpinia):
    client = entra(crea_utente("SEGRETERIA"))
    gruppo = Gruppo.objects.create(ordinale="E77", nome="AVELLINO 7", zona=hirpinia)
    elenco = reverse("organizzazione:gruppi")
    for filtri in ({"q": "e77"}, {"q": "avel 7"}, {"zona": hirpinia.pk}):
        assert list(client.get(elenco, filtri).context["pagina"]) == [gruppo]
    scheda = reverse("organizzazione:gruppo", args=[gruppo.pk])
    client.post(scheda, {})
    gruppo.refresh_from_db()
    assert not gruppo.attivo and storico.di(gruppo).exists()
