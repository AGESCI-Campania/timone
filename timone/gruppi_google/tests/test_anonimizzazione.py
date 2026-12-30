"""Un capo anonimizzato non lascia il suo indirizzo nelle mailing list (A-08)."""

import pytest

from timone.anagrafica.anonimizzazione import anonimizza
from timone.gruppi_google.models import Iscritto

pytestmark = pytest.mark.django_db


def test_l_indirizzo_sparisce_anche_da_una_lista_spenta(lista, crea_capo):
    capo = crea_capo(email="zenobia@example.org", attivo=False)
    crea_capo(email="coppia@example.org")
    altro = crea_capo(email="coppia@example.org", attivo=False)
    con_id = Iscritto.objects.create(lista=lista, indirizzo="zenobia@example.org", google_id="g1")
    senza_id = Iscritto.objects.create(lista=lista, indirizzo="Zenobia@example.org")
    comune = Iscritto.objects.create(lista=lista, indirizzo="coppia@example.org", google_id="g2")
    assert anonimizza(capo) and anonimizza(altro)
    assert not Iscritto.objects.filter(indirizzo__icontains="zenobia").exists()
    # Resta l'id di Google: al prossimo aggiornamento Timone può ancora toglierlo dal gruppo
    assert Iscritto.objects.get(pk=con_id.pk).google_id == "g1"
    assert not Iscritto.objects.filter(pk=senza_id.pk).exists()
    assert Iscritto.objects.filter(pk=comune.pk, indirizzo="coppia@example.org").exists()
