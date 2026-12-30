"""Agganci fra anagrafica e accessi: incarichi e anonimizzazione."""

import datetime

import pytest
from allauth.account.models import EmailAddress

from timone.accounts.models import RichiestaAccesso
from timone.anagrafica import incarichi
from timone.anagrafica.anonimizzazione import anonimizza
from timone.anagrafica.models import TipoIncarico

pytestmark = pytest.mark.django_db
OGGI = datetime.date.today()


def test_un_incarico_aggiorna_subito_i_ruoli(crea_utente):
    segreteria, iro = crea_utente("SEGRETERIA"), crea_utente()
    tipo = TipoIncarico.objects.create(codice="IRO", nome="Organizzazione", posti="DIARCHIA")
    ieri = OGGI - datetime.timedelta(days=1)
    incarico = incarichi.assegna(tipo, iro.capo, ieri, None, segreteria)
    assert iro.ruoli.attivi().get().tipo == "IRO"
    incarichi.cambia_fine(incarico, ieri, segreteria)
    assert not iro.ruoli.attivi().exists()


def test_l_anonimizzazione_toglie_i_dati_dell_account(crea_utente):
    utente = crea_utente()
    email, capo = utente.email, utente.capo
    utente.first_name, utente.email_avvisi = "Anna", "altra@example.org"
    utente.save()
    EmailAddress.objects.create(user=utente, email=email)
    RichiestaAccesso.objects.create(tipo="ACCESSO", capo=capo, email_accesso=email)
    capo.attivo = False
    capo.save()
    assert anonimizza(capo)
    utente.refresh_from_db()
    assert not utente.is_active and utente.email.endswith("@timone.invalid")
    assert utente.first_name == utente.email_avvisi == ""
    assert not EmailAddress.objects.exists() and not RichiestaAccesso.objects.exists()


def test_chi_ha_ancora_un_ruolo_non_diventa_anonimo(crea_utente):
    utente = crea_utente("SEGRETERIA")
    utente.capo.attivo = False
    utente.capo.save()
    assert not anonimizza(utente.capo)
