"""Nessuno cambia il proprio collegamento a un capo, nemmeno per vie traverse (D-07, D-66)."""

import time

import pytest
from django.core.exceptions import ValidationError
from django.urls import reverse

from timone.accounts import collegamenti, inviti, ruoli
from timone.accounts.models import Ruolo, User

pytestmark = pytest.mark.django_db


@pytest.fixture
def senza_capo(crea_utente):
    """senza_capo("SEGRETERIA") -> account con quel ruolo, non collegato a nessun capo."""

    def crea(tipo: str) -> User:
        utente = crea_utente(tipo)
        utente.capo = None
        utente.save()
        riletto = User.objects.get(pk=utente.pk)
        riletto.__dict__["lettura_gruppi"] = time.time()  # entrato da poco con Sestante
        return riletto

    return crea


def test_dando_l_accesso_a_un_capo_non_ci_si_collega_da_soli(senza_capo, crea_capo):
    segreteria, capo = senza_capo("SEGRETERIA"), crea_capo()
    with pytest.raises(inviti.EmailGiaUsata):
        inviti.assicura_accesso(capo, segreteria.email, richiesto_da=segreteria)
    with pytest.raises(inviti.EmailGiaUsata):
        ruoli.assegna(
            capo, Ruolo.Tipo.REDAZIONE_NEWSLETTER, assegnato_da=segreteria, email=segreteria.email
        )
    segreteria.refresh_from_db()
    assert segreteria.capo_id is None


def test_dando_l_accesso_non_si_tocca_l_account_di_un_amministratore(senza_capo, crea_capo):
    segreteria, admin, altro_admin = (senza_capo(t) for t in ("SEGRETERIA", "ADMIN", "ADMIN"))
    capo = crea_capo()
    with pytest.raises(inviti.EmailGiaUsata):
        inviti.assicura_accesso(capo, admin.email, richiesto_da=segreteria)
    assert inviti.assicura_accesso(capo, admin.email, richiesto_da=altro_admin).utente == admin


def test_l_account_di_un_altra_persona_senza_capo_si_collega(senza_capo, crea_capo):
    segreteria, altra = senza_capo("SEGRETERIA"), senza_capo("SEGRETERIA")
    assert (
        inviti.assicura_accesso(crea_capo(), altra.email, richiesto_da=segreteria).utente == altra
    )


def test_impersonando_un_collega_non_si_cambia_il_proprio_account(
    entra, senza_capo, crea_utente, crea_capo
):
    segreteria, collega, capo = senza_capo("SEGRETERIA"), crea_utente("SEGRETERIA"), crea_capo()
    client = entra(segreteria)
    client.post("/accessi/impersona/", {"user_pk": collega.pk})
    risposta = client.post(
        reverse("accounts:utente", args=[segreteria.pk]),
        {"azione": "collega", "codice_socio": capo.codice_socio},
    )
    assert risposta.status_code == 403
    segreteria.refresh_from_db()
    assert segreteria.capo_id is None
    # Lo stesso nel servizio, che si raggiunge anche dalle richieste di collegamento
    collega.utente_reale = segreteria
    with pytest.raises(ValidationError):
        collegamenti.collega(segreteria, capo, da=collega)
    with pytest.raises(inviti.EmailGiaUsata):
        inviti.assicura_accesso(capo, segreteria.email, richiesto_da=collega)
