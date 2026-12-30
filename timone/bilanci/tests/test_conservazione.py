"""Eliminazione di eventi, bilanci e documenti dopo dieci anni (A-08)."""

import datetime

import pytest
from django.utils import timezone

from timone.anagrafica.anonimizzazione import trattenuto
from timone.bilanci.conservazione import elimina_eventi_scaduti
from timone.bilanci.models import Bilancio, DocumentoGenerato
from timone.core import storico
from timone.core.anno import anno_scout, fine, inizio
from timone.eventi.models import CapoCampo, Evento
from timone.gruppi_google.models import MailingList

ULTIMO_SCADUTO = fine(anno_scout() - 11)
PRIMO_DA_TENERE = inizio(anno_scout() - 10)


def _al(evento, giorno, inviato=None):
    Evento.objects.filter(pk=evento.pk).update(dal=giorno, al=giorno)
    momento = timezone.make_aware(datetime.datetime.combine(inviato or giorno, datetime.time(12)))
    Bilancio.objects.filter(evento=evento, inviato_il__isnull=False).update(inviato_il=momento)


def test_spariscono_bilanci_file_e_capicampo(al_consuntivo, django_capture_on_commit_callbacks):
    (vecchio, capocampo), (nuovo, altro) = al_consuntivo(), al_consuntivo()
    _al(vecchio, ULTIMO_SCADUTO)
    _al(nuovo, PRIMO_DA_TENERE)
    file = DocumentoGenerato.objects.filter(evento=vecchio).first().file
    voci = storico.di(vecchio)
    assert file.storage.exists(file.name) and voci.exists()
    assert not trattenuto(capocampo.capo) or capocampo.ruoli.exists()
    with django_capture_on_commit_callbacks(execute=True):
        assert elimina_eventi_scaduti() == 1
    assert list(Evento.objects.all()) == [nuovo]
    assert not file.storage.exists(file.name) and not voci.exists()
    assert set(CapoCampo.objects.values_list("capo", flat=True)) == {altro.capo_id}
    assert DocumentoGenerato.objects.exists() and Bilancio.objects.count() == 2


def test_conta_anche_l_anno_dell_invio(al_consuntivo):
    evento, _ = al_consuntivo()
    _al(evento, ULTIMO_SCADUTO, inviato=PRIMO_DA_TENERE)
    assert elimina_eventi_scaduti() == 0


def test_un_evento_ancora_collegato_resta_intero(al_consuntivo):
    evento, _ = al_consuntivo()
    _al(evento, ULTIMO_SCADUTO)
    MailingList.objects.create(
        nome="Staff", indirizzo="staff@example.org", evento=evento, data_chiusura=PRIMO_DA_TENERE
    )
    assert elimina_eventi_scaduti() == 0
    assert evento.capicampo.exists() and evento.documenti_bilancio.exists()


@pytest.mark.django_db
def test_evento_senza_date():
    vecchio = Evento.objects.create(titolo="Senza date")
    nuovo = Evento.objects.create(titolo="Senza date, nuovo")
    solo_inizio = Evento.objects.create(titolo="Solo inizio", dal=PRIMO_DA_TENERE)
    Evento.objects.filter(pk__in=(vecchio.pk, solo_inizio.pk)).update(
        creato_il=timezone.now() - datetime.timedelta(days=366 * 11)
    )
    assert elimina_eventi_scaduti() == 1
    assert set(Evento.objects.all()) == {nuovo, solo_inizio}
