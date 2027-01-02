"""Ruolo di segreteria scaduto nella sessione o sospeso (D-82), visto dalle note spese."""

import datetime

import pytest
from django.urls import reverse
from django.utils import timezone

from timone.accounts.models import User
from timone.eventi.models import Evento
from timone.note_spese import transizioni
from timone.note_spese.models import NotaSpese

pytestmark = pytest.mark.django_db
SCADUTA = 4 * 3600 + 1


def test_scaduto_mentre_si_crea_un_evento_per_altri(segreteria, entra):
    """Non deve nascere l'evento provvisorio di un capo, né una nota a proprio nome."""
    indirizzo, dati = reverse("note_spese:nuovo_evento") + "?altri=1", {"dal": "2026-12-01"}
    risposta = entra(segreteria, secondi=SCADUTA).post(indirizzo, {**dati, "titolo": "Uno"})
    assert risposta.status_code == 403 and not Evento.objects.exists()
    risposta = entra(segreteria).post(indirizzo, {**dati, "titolo": "Due"})
    assert risposta.headers["Location"].startswith(reverse("note_spese:nuova_per_altri"))
    assert Evento.objects.get().convalidato


def test_una_nota_altrui_a_ruolo_scaduto_propone_la_conferma(
    crea_nota, capo, segreteria, entra, settings
):
    settings.SOCIALACCOUNT_PROVIDERS = {"openid_connect": {"APPS": []}}
    nota = transizioni.invia(crea_nota(capo), capo, dichiarazione=True)
    indirizzo = reverse("note_spese:dettaglio", args=[nota.pk])
    assert entra(segreteria).get(indirizzo).status_code == 200
    risposta = entra(segreteria, secondi=SCADUTA).get(indirizzo)
    assert risposta.status_code == 404
    assert "/accounts/oidc/sestante/login/" in risposta.content.decode()


@pytest.mark.parametrize("sospesa", [False, True])
def test_nota_rimandata_avvisa_chi_e_ancora_in_segreteria(
    crea_nota,
    crea_utente,
    capo,
    segreteria,
    porta,
    nomina,
    sospesa,
    mailoutbox,
    django_capture_on_commit_callbacks,
):
    collega, iro = crea_utente("SEGRETERIA"), nomina("IRO", "F")
    nota = porta(crea_nota(capo), capo, "APPROVATA")
    NotaSpese.objects.filter(pk=nota.pk).update(approvata_da=segreteria)
    if sospesa:
        da_60_giorni = timezone.now() - datetime.timedelta(days=60)
        User.objects.filter(pk=segreteria.pk).update(gruppi_letti_il=da_60_giorni)
    mailoutbox.clear()
    with django_capture_on_commit_callbacks(execute=True):
        transizioni.rimanda(NotaSpese.objects.get(pk=nota.pk), iro, "Manca")
    a = {m.to[0] for m in mailoutbox}
    assert collega.email in a if sospesa else segreteria.email in a
    assert (segreteria.email in a) is not sospesa
