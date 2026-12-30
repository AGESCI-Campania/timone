"""Un parametro non numerico è una richiesta sbagliata, non un errore del server."""

import pytest
from django.urls import reverse

pytestmark = pytest.mark.django_db


def test_chiavi_non_numeriche(entra, crea_utente):
    client, altro = entra(crea_utente("SEGRETERIA")), crea_utente()
    for indirizzo, dati in (
        (
            reverse("accounts:utente", args=[altro.pk]),
            {"azione": "revoca_ruolo", "ruolo": "x"},
        ),
        (reverse("accounts:richieste"), {"richiesta": "x", "azione": "approva"}),
    ):
        assert client.post(indirizzo, dati).status_code == 404
