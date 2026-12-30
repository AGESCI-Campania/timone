"""Rimborsi chilometrici (D-20)."""

import datetime
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.utils import timezone

from timone.note_spese import caricamento, chilometri, compilazione
from timone.note_spese.interfacce import piattaforma
from timone.note_spese.models import TariffaChilometrica

Fascia = TariffaChilometrica.Fascia


@pytest.mark.parametrize(
    ("occupanti", "km", "attesa"),
    [
        (1, "200", Fascia.BREVE),
        (2, "200.0", Fascia.BREVE),
        (2, "200.1", Fascia.LUNGA),
        (3, "200.1", Fascia.TRE_O_PIU),
        (3, "10", Fascia.TRE_O_PIU),
    ],
)
def test_fascia(occupanti, km, attesa):
    assert chilometri.fascia_per(occupanti, Decimal(km)) == attesa


def test_tariffe_iniziali_dal_12_ottobre_2026():
    TariffaChilometrica.objects.all().delete()
    caricamento.tariffe()
    assert chilometri.tariffa(Fascia.BREVE, datetime.date(2026, 10, 11)) is None
    dodici = datetime.date(2026, 10, 12)
    assert [chilometri.tariffa(f, dodici) for f in Fascia] == [40, 30, 25]


def test_cambio_di_tariffa_ogni_riga_usa_quella_del_suo_giorno(crea_nota, capo, viaggio):
    oggi = timezone.localdate()
    ieri = oggi - datetime.timedelta(days=1)
    TariffaChilometrica.objects.filter(fascia=Fascia.BREVE).update(al=ieri)
    nuova = TariffaChilometrica(fascia=Fascia.BREVE, centesimi_km=50, dal=oggi)
    nuova.full_clean()
    nuova.save()
    nota = crea_nota(capo, importo=None)
    prima = viaggio(nota, capo, "Napoli", "Roma", data=ieri)
    dopo = viaggio(nota, capo, "Roma", "Napoli", data=oggi)
    prima.refresh_from_db()
    assert (prima.importo, dopo.importo) == (30_00, 50_00)


def test_tariffe_sovrapposte_non_ammesse():
    with pytest.raises(ValidationError):
        TariffaChilometrica(
            fascia=Fascia.BREVE, centesimi_km=50, dal=datetime.date(2027, 1, 1)
        ).full_clean()


def test_andata_e_ritorno_oltre_200_usa_la_fascia_lunga_su_tutti_i_km(crea_nota, capo, viaggio, km):
    """La cella H25 dell'Allegato A darebbe zero: qui il rimborso c'è."""
    km.update(Napoli=100, Roma="100.1")
    nota = crea_nota(capo, importo=None)
    andata = viaggio(nota, capo, "Napoli", "Roma")
    assert andata.importo == 30_00
    ritorno = viaggio(nota, capo, "Roma", "Napoli")
    andata.refresh_from_db()
    assert (andata.importo, ritorno.importo) == (25_00, 25_03)  # 2502,5 centesimi: metà in su
    assert nota.totale == 50_03


def test_occupanti_del_tratto_piu_lungo(crea_nota, capo, viaggio, km, crea_capo):
    km.update(Napoli=80, Roma=100)
    due = [piattaforma().persona(f"capo-{crea_capo().pk}") for _ in range(2)]
    nota = crea_nota(capo, importo=None)
    andata = viaggio(nota, capo, "Napoli", "Roma", passeggeri=due)
    ritorno = viaggio(nota, capo, "Roma", "Napoli")
    andata.refresh_from_db()
    assert (andata.fascia, ritorno.fascia) == (Fascia.BREVE, Fascia.BREVE)
    km["Roma"] = 80
    compilazione.elimina_riga(ritorno, capo)
    ritorno = viaggio(nota, capo, "Roma", "Napoli")  # a parità conta il numero maggiore
    assert (ritorno.fascia, ritorno.importo) == (Fascia.TRE_O_PIU, 32_00)


def test_altri_spostamenti_ogni_tratta_da_sola(crea_nota, capo, viaggio, km):
    km.update(Napoli=200, Roma=201)
    nota = crea_nota(capo, importo=None)
    a = viaggio(nota, capo, "Napoli", "Roma", voce="auto-altro", altri=["Uno", "Due", "Tre"])
    b = viaggio(nota, capo, "Roma", "Napoli", voce="auto-altro")
    assert (a.importo, b.importo) == (60_00, 50_25)


def test_aggiungi_ritorno_inverte_e_copia(crea_nota, capo, viaggio, crea_capo):
    amico = piattaforma().persona(f"capo-{crea_capo().pk}")
    nota = crea_nota(capo, importo=None)
    andata = viaggio(nota, capo, "Napoli", "Roma", passeggeri=[amico], altri=["Ospite"])
    ritorno = compilazione.aggiungi_ritorno(andata, capo, andata.data)
    assert (ritorno.partenza, ritorno.arrivo) == (andata.arrivo, andata.partenza)
    assert {p.nome for p in ritorno.passeggeri.all()} == {amico.nome, "Ospite"}
    with pytest.raises(ValidationError):
        compilazione.aggiungi_ritorno(andata, capo, andata.data)


def test_senza_distanza_la_riga_resta_e_si_riprova(crea_nota, capo, viaggio, km):
    km.update(Napoli=None, Roma=100)
    nota = crea_nota(capo, importo=None)
    andata = viaggio(nota, capo, "Napoli", "Roma")
    ritorno = viaggio(nota, capo, "Roma", "Napoli")
    assert andata.importo is None and ritorno.importo is None  # la fascia non si può sapere
    km["Napoli"] = 50
    assert compilazione.riprova_distanze(nota, capo) == 0
    andata.refresh_from_db()
    assert andata.importo == 15_00


def test_la_distanza_congelata_non_si_richiede(crea_nota, capo, viaggio, km):
    nota = crea_nota(capo, importo=None)
    riga = viaggio(nota, capo, "Napoli", "Roma")
    km["Napoli"] = 999
    riga = viaggio(nota, capo, "Napoli", "Roma", riga=riga, targa="bb 111-bb")
    assert (riga.distanza_km, riga.targa) == (100, "BB111BB")
    riga = viaggio(nota, capo, "Napoli", "Salerno", riga=riga)
    assert riga.distanza_km == 999


def test_chi_guida_non_e_un_passeggero(crea_nota, capo, viaggio):
    nota = crea_nota(capo, importo=None)
    with pytest.raises(ValidationError):
        viaggio(
            nota, capo, "Napoli", "Roma", passeggeri=[piattaforma().persona(f"capo-{capo.capo_id}")]
        )
    with pytest.raises(ValidationError):
        viaggio(nota, capo, "Napoli", "Napoli")
