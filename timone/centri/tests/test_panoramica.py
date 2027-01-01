"""I numeri in cima ai centri di costo: conteggi, solo sui centri che chi guarda può vedere."""

import pytest
from django.urls import reverse

from timone.centri import budget
from timone.centri.models import Budget, CentroDiCosto
from timone.core.anno import anno_scout

pytestmark = pytest.mark.django_db


def url():
    return reverse("centri:panoramica")


def pagina(client):
    risposta = client.get(url())
    assert risposta.status_code == 200
    assert risposta.content.decode().count("<h1") == 1
    return risposta


def numeri(client):
    return {n["etichetta"]: (n["valore"], n["tono"]) for n in pagina(client).context["numeri"]}


@pytest.fixture
def centri(monkeypatch):
    """Uno sforato, uno a rischio, uno senza budget e uno non più attivo."""
    sforato, rischio, senza = (
        CentroDiCosto.objects.create(codice=c, nome=f"Centro {c}") for c in "ABC"
    )
    CentroDiCosto.objects.create(codice="D", nome="Chiuso", attivo=False)
    for centro in (sforato, rischio):
        Budget.objects.create(centro=centro, anno=anno_scout(), importo=100_00)
    monkeypatch.setattr(budget, "FONTI_SPESO", [lambda c, a: {sforato.pk: 200_00}])
    monkeypatch.setattr(budget, "FONTI_IMPEGNATO", [lambda c, a: {rischio.pk: 200_00}])
    return sforato, rischio, senza


def test_chi_gestisce_conta_tutti(centri, crea_utente, entra):
    assert numeri(entra(crea_utente("SEGRETERIA"))) == {
        "Centri attivi": (3, ""),
        "Centro sforato": (1, "urgente"),
        "Centro a rischio": (1, ""),
        "Centro senza budget": (1, ""),
    }


def test_un_incaricato_conta_solo_il_proprio(centri, crea_utente, entra):
    utente = crea_utente("INCARICATO_CDC", centro=centri[2])

    assert numeri(entra(utente)) == {
        "Centro attivo": (1, ""),
        "Centri sforati": (0, ""),
        "Centri a rischio": (0, ""),
        "Centro senza budget": (1, ""),
    }


def test_chi_non_ha_centri_non_entra(centri, crea_utente, entra):
    assert entra(crea_utente()).get(url()).status_code == 403


def test_nessun_centro(crea_utente, entra):
    risposta = pagina(entra(crea_utente("SEGRETERIA")))
    corpo = risposta.content.decode()
    assert "timone-vuoto" in corpo and "Nuovo centro" in corpo
    assert risposta.context["numeri"] == []
