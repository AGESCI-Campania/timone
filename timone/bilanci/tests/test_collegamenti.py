"""Bilanci, note spese, liste e conservazione: i punti in cui i moduli si toccano."""

import datetime

from django.utils import timezone

from timone.anagrafica.anonimizzazione import trattenuto
from timone.bilanci.models import Bilancio
from timone.core import cose_da_fare
from timone.eventi import services as eventi
from timone.eventi.models import CapoCampo, Evento


def _evento(capo) -> Evento:
    oggi = timezone.localdate()
    evento = Evento.objects.create(titolo="Campo", dal=oggi, al=oggi)
    CapoCampo.objects.create(evento=evento, capo=capo, posto=1)
    return evento


def test_i_capicampo_di_un_bilancio_inviato_restano_identificabili(crea_capo):
    capo = crea_capo()
    evento = _evento(capo)
    assert not trattenuto(capo)
    Bilancio.objects.filter(evento=evento, fase="PREVENTIVO").update(
        inviato_il=timezone.now(), variante="METODO"
    )
    assert trattenuto(capo)
    vecchio = timezone.localdate().replace(day=1)
    Evento.objects.filter(pk=evento.pk).update(
        dal=vecchio.replace(year=vecchio.year - 12), al=vecchio.replace(year=vecchio.year - 12)
    )
    assert trattenuto(capo)  # inviato quest'anno
    Bilancio.objects.filter(evento=evento, fase="PREVENTIVO").update(
        inviato_il=timezone.now() - datetime.timedelta(days=366 * 12)
    )
    assert not trattenuto(capo)


def test_cose_da_fare(crea_utente):
    capocampo, segreteria = crea_utente(), crea_utente("SEGRETERIA")
    evento = _evento(capocampo.capo)
    Bilancio.objects.filter(evento=evento, fase="PREVENTIVO").update(
        compilatore=capocampo.capo, aperto_il=timezone.now()
    )
    eventi.crea_provvisorio("Da vedere", utente=capocampo)
    assert "Preventivo da compilare: Campo" in {c.etichetta for c in cose_da_fare.per(capocampo)}
    assert "Eventi da convalidare" in {c.etichetta for c in cose_da_fare.per(segreteria)}
    assert "Eventi da convalidare" not in {c.etichetta for c in cose_da_fare.per(capocampo)}
