"""Promemoria ai capi e riepilogo a chi lavora le note."""

import datetime

import pytest
from django.core.exceptions import PermissionDenied
from django.urls import reverse
from django.utils import timezone

from timone.note_spese import anticipi, promemoria, transizioni
from timone.note_spese.models import Impostazioni, Promemoria


@pytest.fixture
def giro(django_capture_on_commit_callbacks, mailoutbox):
    """giro(lavoro) -> email partite in quel giro dello scheduler."""

    def fai(lavoro):
        mailoutbox.clear()
        with django_capture_on_commit_callbacks(execute=True):
            lavoro()
        return list(mailoutbox)

    return fai


# --- Promemoria


def test_bozza_ogni_settimana_mai_due_volte(crea_nota, capo, e_il, giro):
    e_il(2027, 3, 1)
    crea_nota(capo)
    e_il(2027, 3, 7)
    assert not giro(promemoria.promemoria)  # non ancora una settimana
    e_il(2027, 3, 8)
    (email,) = giro(promemoria.promemoria)
    assert email.to == [capo.email] and "bozza" in email.body
    assert not giro(promemoria.promemoria)  # lo scheduler è ripartito
    e_il(2027, 3, 14)
    assert not giro(promemoria.promemoria)
    e_il(2027, 3, 15)
    assert len(giro(promemoria.promemoria)) == 1


def test_ogni_giorno_dal_16_al_30_settembre(crea_nota, capo, e_il, giro):
    e_il(2027, 9, 14)
    crea_nota(capo)
    partiti = []
    for giorno in range(15, 31):
        e_il(2027, 9, giorno)
        partiti += [giorno] * len(giro(promemoria.promemoria))
        partiti += [giorno] * len(giro(promemoria.promemoria))
    assert partiti == list(range(16, 31))
    e_il(2027, 10, 1)
    assert not giro(promemoria.promemoria)


def test_un_solo_avviso_con_tutte_le_voci(
    crea_nota, crea_anticipo, capo, porta, segreteria, nomina, e_il, giro
):
    e_il(2027, 3, 1)
    crea_nota(capo)
    nota = porta(crea_nota(capo), capo, "IN_VERIFICA")
    transizioni.chiedi_integrazione(nota, segreteria, nota.righe.get(), "Illeggibile")
    altra = crea_anticipo(capo, "EROGATO", firma=nomina("IRO", "F"))
    e_il(2027, 3, 9)
    (email,) = giro(promemoria.promemoria)
    assert "bozza" in email.body and "nuovo giustificativo" in email.body
    # La nota inviata per lo stesso evento è in lavorazione: l'anticipo non dipende più dal capo
    assert str(altra) not in email.body


def test_anticipo_aperto(crea_anticipo, crea_nota, capo, porta, segreteria, nomina, e_il, giro):
    iro = nomina("IRO", "F")
    e_il(2027, 3, 1)
    a = crea_anticipo(capo, "EROGATO", firma=iro)
    e_il(2027, 3, 9)
    (email,) = giro(promemoria.promemoria)
    assert "ancora aperto" in email.body
    porta(crea_nota(capo), capo, "LIQUIDATA", iro)
    e_il(2027, 3, 20)
    (email,) = giro(promemoria.promemoria)
    assert "da restituire 60,00" in email.body
    a.refresh_from_db()
    anticipi.registra_restituzione(a, segreteria, data=timezone.localdate(), riferimento="x")
    e_il(2027, 4, 9)
    assert not giro(promemoria.promemoria)


def test_niente_a_chi_ha_finito_o_e_disattivato(crea_nota, capo, crea_utente, porta, e_il, giro):
    e_il(2027, 3, 1)
    porta(crea_nota(capo), capo, "INVIATA")
    spento = crea_utente()
    crea_nota(spento)
    spento.is_active = False
    spento.save()
    e_il(2027, 3, 9)
    assert not giro(promemoria.promemoria)


def test_non_di_notte(crea_nota, capo, monkeypatch, giro):
    adesso = datetime.datetime(2027, 3, 9, 3, tzinfo=datetime.UTC)
    crea_nota(capo)
    monkeypatch.setattr(timezone, "now", lambda: adesso)
    assert not giro(promemoria.promemoria)
    assert not Promemoria.objects.exists()


def test_un_utente_che_fallisce_non_ferma_gli_altri(
    crea_nota, capo, crea_utente, e_il, giro, monkeypatch
):
    e_il(2027, 3, 1)
    crea_nota(capo)
    altro = crea_utente()
    crea_nota(altro)
    e_il(2027, 3, 9)
    vero = promemoria._manda

    def manda(utente, *args):
        if utente == capo:
            raise RuntimeError
        return vero(utente, *args)

    monkeypatch.setattr(promemoria, "_manda", manda)
    assert [m.to for m in giro(promemoria.promemoria)] == [[altro.email]]


# --- Riepilogo


def test_riepilogo_lunedi_e_giovedi_alle_otto(
    crea_nota, capo, porta, segreteria, nomina, e_il, giro
):
    iro = nomina("IRO", "F")
    e_il(2027, 2, 28)  # domenica
    porta(crea_nota(capo), capo, "APPROVATA")
    porta(crea_nota(capo), capo, "INVIATA")
    assert not giro(promemoria.riepilogo)
    e_il(2027, 3, 1)
    email = {m.to[0]: m.body for m in giro(promemoria.riepilogo)}
    assert set(email) == {segreteria.email, iro.email}
    assert "da autorizzare: 1" in email[iro.email] and "verificare" not in email[iro.email]
    assert "da verificare: 1" in email[segreteria.email]
    assert capo.capo.cognome not in "".join(email.values())  # solo numeri
    assert not giro(promemoria.riepilogo)  # lo scheduler è ripartito
    e_il(2027, 3, 2)
    assert not giro(promemoria.riepilogo)
    e_il(2027, 3, 4)
    assert len(giro(promemoria.riepilogo)) == 2


def test_riepilogo_solo_se_aspetta_qualcosa(segreteria, nomina, e_il, giro):
    nomina("IRO", "F")
    e_il(2027, 3, 1)
    assert not giro(promemoria.riepilogo)


def test_riepilogo_non_prima_dell_ora(crea_nota, capo, porta, segreteria, giro, monkeypatch):
    porta(crea_nota(capo), capo, "INVIATA")
    ora = datetime.datetime(2027, 3, 1, 6, 59, tzinfo=datetime.UTC)  # 7:59 in Italia
    monkeypatch.setattr(timezone, "now", lambda: ora)
    assert not giro(promemoria.riepilogo)
    dopo = ora + datetime.timedelta(minutes=2)
    monkeypatch.setattr(timezone, "now", lambda: dopo)
    assert len(giro(promemoria.riepilogo)) == 1


def test_riepilogo_ai_responsabili_se_mancano_gli_incaricati(
    crea_nota, capo, porta, nomina, segreteria, crea_utente, e_il, giro
):
    amministratore = crea_utente("ADMIN")
    porta(crea_nota(capo), capo, "APPROVATA")
    e_il(2027, 3, 1)
    assert [m.to for m in giro(promemoria.riepilogo)] == [[amministratore.email]]
    responsabile = nomina("RR", "F")
    e_il(2027, 3, 4)
    assert [m.to for m in giro(promemoria.riepilogo)] == [[responsabile.email]]


def test_giorni_e_ora_si_cambiano_dal_pannello(crea_utente, segreteria, entra, e_il, giro):
    url = reverse("note_spese:riepilogo")
    assert entra(segreteria).get(url).status_code == 403
    with pytest.raises(PermissionDenied):
        promemoria.cambia_riepilogo(segreteria, giorni=[], ora=1)
    client = entra(crea_utente("ADMIN"))
    assert "Riepilogo delle note spese" in client.get(reverse("core:impostazioni")).content.decode()
    assert client.get(url).status_code == 200
    assert client.post(url, {"giorni": ["1", "4"], "ora": "18"}).status_code == 302
    attuali = Impostazioni.correnti()
    assert (attuali.riepilogo_giorni, attuali.riepilogo_ora) == ([1, 4], 18)
    client.post(url, {"ora": "8"})  # nessun giorno: spento
    assert Impostazioni.correnti().riepilogo_giorni == []


def test_i_lavori_sono_nello_scheduler():
    from timone.core.management.commands.scheduler import LAVORI

    nomi = {getattr(lavoro, "__name__", "") for lavoro in LAVORI}
    assert {"promemoria", "riepilogo", "copie_su_drive"} <= nomi
