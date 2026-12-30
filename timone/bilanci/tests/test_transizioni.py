"""Compilatore unico, fasi, riapertura, promemoria."""

import datetime
import threading

import pytest
from django.db import connection
from django.utils import timezone

from timone.bilanci import promemoria, services, transizioni
from timone.bilanci.models import Bilancio, DocumentoGenerato
from timone.bilanci.transizioni import Stato, fasi, indica_compilatore, invia, riapri, stato
from timone.core import notifiche, storico
from timone.eventi import services as eventi
from timone.eventi.models import Evento
from timone.eventi.services import Persona, RegolaViolata

from .conftest import OGGI

P, C = "PREVENTIVO", "CONSUNTIVO"


def ora(evento):
    return stato(*fasi(Evento.objects.get(pk=evento.pk)))


def compilatore(evento, fase=P):
    return Bilancio.objects.get(evento=evento, fase=fase).compilatore


def test_le_due_fasi_nascono_con_l_evento(crea_evento):
    assert crea_evento().bilanci.count() == 2


def test_la_prima_indicazione_vince(crea_evento, capocampo, segreteria):
    uno, due = capocampo(), capocampo()
    evento = crea_evento(uno, due)
    indica_compilatore(evento, P, uno.capo, utente=uno)
    with pytest.raises(RegolaViolata, match="Il compilatore è già"):
        indica_compilatore(evento, P, due.capo, utente=due)
    # Il compilatore cede, la segreteria riassegna, e tutto resta nello storico
    indica_compilatore(evento, P, due.capo, utente=uno)
    with pytest.raises(RegolaViolata):
        indica_compilatore(evento, P, uno.capo, utente=uno)
    indica_compilatore(evento, P, uno.capo, utente=segreteria)
    voci = storico.di(Bilancio.objects.get(evento=evento, fase=P)).filter(
        azione="bilancio.compilatore"
    )
    assert [v.dettagli["a"] for v in voci] == [uno.capo_id, due.capo_id, uno.capo_id]


@pytest.mark.django_db(transaction=True)
def test_compilatore_unico_con_richieste_contemporanee(crea_evento, capocampo):
    uno, due = capocampo(), capocampo()
    evento = crea_evento(uno, due)
    partenza, esiti = threading.Barrier(2), []

    def prova(utente):
        try:
            partenza.wait(timeout=10)
            indica_compilatore(evento, P, utente.capo, utente=utente)
            esiti.append(utente.capo)
        except RegolaViolata:
            esiti.append(None)
        finally:
            connection.close()

    fili = [threading.Thread(target=prova, args=(u,)) for u in (uno, due)]
    for filo in fili:
        filo.start()
    for filo in fili:
        filo.join(timeout=20)
    assert len(esiti) == 2 and esiti.count(None) == 1
    assert compilatore(evento) in esiti


def test_chi_puo_essere_e_indicare_il_compilatore(crea_evento, capocampo, crea_utente):
    uno, delegato, estraneo = capocampo(), capocampo(), capocampo()
    evento = crea_evento(uno)
    with pytest.raises(RegolaViolata, match="capocampo o un delegato"):
        indica_compilatore(evento, P, estraneo.capo, utente=uno)
    eventi.delega(evento, delegato.capo, utente=uno)
    for utente in (delegato, estraneo, crea_utente("IRO")):
        with pytest.raises(RegolaViolata, match="uno dei capicampo"):
            indica_compilatore(evento, P, uno.capo, utente=utente)
    indica_compilatore(evento, P, delegato.capo, utente=uno)
    assert compilatore(evento) == delegato.capo


def test_solo_il_compilatore_modifica(crea_evento, capocampo, segreteria, riga):
    uno, due = capocampo(), capocampo()
    evento = crea_evento(uno, due)
    with pytest.raises(RegolaViolata):
        riga(evento, P, uno)
    indica_compilatore(evento, P, uno.capo, utente=uno)
    riga(evento, P, uno)
    for utente in (due, segreteria):
        with pytest.raises(RegolaViolata, match="solo chi è indicato"):
            riga(evento, P, utente)


def test_se_cade_la_delega_la_fase_resta_senza_compilatore(crea_evento, capocampo, riga):
    uno, delegato = capocampo(), capocampo()
    evento = crea_evento(uno)
    delega = eventi.delega(evento, delegato.capo, utente=uno)
    indica_compilatore(evento, P, delegato.capo, utente=uno)
    eventi.revoca_delega(delega, utente=uno)
    assert compilatore(evento) is None
    with pytest.raises(RegolaViolata):
        riga(evento, P, delegato)
    indica_compilatore(evento, P, uno.capo, utente=uno)


def test_delega_scaduta_del_compilatore(crea_evento, capocampo, riga):
    uno, delegato = capocampo(), capocampo()
    evento = crea_evento(uno)
    eventi.delega(evento, delegato.capo, utente=uno)
    indica_compilatore(evento, P, delegato.capo, utente=uno)
    fine = OGGI - datetime.timedelta(days=91)
    Evento.objects.filter(pk=evento.pk).update(dal=fine, al=fine)
    with pytest.raises(RegolaViolata):  # anche prima che passi il lavoro periodico
        riga(evento, P, delegato)
    eventi.chiudi_deleghe_scadute()
    assert compilatore(evento) is None


def test_capocampo_tolto_revoca_a_cascata(crea_evento, capocampo, segreteria):
    uno, due, delegato = capocampo(), capocampo(), capocampo()
    evento = crea_evento(uno, due)
    eventi.delega(evento, delegato.capo, utente=uno)
    indica_compilatore(evento, P, delegato.capo, utente=uno)
    eventi.imposta_capicampo(evento, [Persona(due.capo, "")], utente=segreteria)
    assert compilatore(evento) is None


# --- Fasi ------------------------------------------------------------------------------------


def test_le_quattro_fasi(crea_evento, capocampo, riga):
    utente = capocampo()
    evento = crea_evento(utente)
    assert ora(evento) == Stato.PREVENTIVO_DA_COMPILARE
    with pytest.raises(RegolaViolata, match="dopo l'invio del preventivo"):
        indica_compilatore(evento, C, utente.capo, utente=utente)
    indica_compilatore(evento, P, utente.capo, utente=utente)
    invia(evento, P, utente=utente)
    assert ora(evento) == Stato.PREVENTIVO_INVIATO
    with pytest.raises(RegolaViolata, match="già stato inviato"):
        riga(evento, P, utente)
    with pytest.raises(RegolaViolata, match="già stato inviato"):
        invia(evento, P, utente=utente)
    indica_compilatore(evento, C, utente.capo, utente=utente)
    assert ora(evento) == Stato.CONSUNTIVO_DA_COMPILARE
    invia(evento, C, utente=utente)
    assert ora(evento) == Stato.CONSUNTIVO_INVIATO
    tipi = DocumentoGenerato.objects.filter(evento=evento).values_list("tipo", flat=True)
    assert sorted(tipi) == ["CONSUNTIVO", "DICHIARAZIONE", "PREVENTIVO"]


def test_per_inviare_servono_i_dati_dell_evento(crea_evento, capocampo):
    utente = capocampo()
    evento = crea_evento(utente, localita="", tipo="ross")
    indica_compilatore(evento, P, utente.capo, utente=utente)
    with pytest.raises(RegolaViolata, match="località"):
        invia(evento, P, utente=utente)
    dati = {"tipo": evento.tipo, "dal": OGGI, "al": OGGI, "localita": "Qui", "titolo": "No"}
    services.completa_evento(evento, P, dati, utente=utente)
    invia(evento, P, utente=utente)
    evento.refresh_from_db()
    assert (evento.localita, evento.titolo) == ("Qui", "Campo di prova")


def test_la_scadenza_passata_non_blocca(crea_evento, capocampo):
    utente = capocampo()
    evento = crea_evento(utente, scadenza_preventivo=OGGI - datetime.timedelta(days=40))
    assert transizioni.in_ritardo(*fasi(evento))
    indica_compilatore(evento, P, utente.capo, utente=utente)
    invia(evento, P, utente=utente)
    assert not transizioni.in_ritardo(*fasi(Evento.objects.get(pk=evento.pk)))


def test_riapre_solo_la_segreteria_con_motivo(al_consuntivo, segreteria, riga, crea_utente):
    evento, utente = al_consuntivo()
    for altro in (utente, crea_utente("IRO")):
        with pytest.raises(RegolaViolata, match="solo la segreteria"):
            riapri(evento, P, "motivo", utente=altro)
    with pytest.raises(RegolaViolata, match="motivo"):
        riapri(evento, P, "  ", utente=segreteria)
    spesa = riga(evento, C, utente)
    with pytest.raises(RegolaViolata, match="contiene già delle righe"):
        riapri(evento, P, "errore", utente=segreteria)
    services.togli_riga(evento, C, spesa.pk, utente=utente)
    riapri(evento, P, "errore", utente=segreteria)
    assert ora(evento) == Stato.PREVENTIVO_DA_COMPILARE
    with pytest.raises(RegolaViolata):
        riga(evento, C, utente)
    assert DocumentoGenerato.objects.get(evento=evento).superato_il
    invia(evento, P, utente=utente)
    assert DocumentoGenerato.objects.filter(evento=evento, superato_il=None).count() == 1


def test_riapertura_del_consuntivo(al_consuntivo, segreteria, riga):
    evento, utente = al_consuntivo()
    invia(evento, C, utente=utente)
    with pytest.raises(RegolaViolata, match="già stato inviato"):
        riapri(evento, P, "x", utente=segreteria)
    riapri(evento, C, "manca una spesa", utente=segreteria)
    assert ora(evento) == Stato.CONSUNTIVO_DA_COMPILARE
    riga(evento, C, utente)
    superati = DocumentoGenerato.objects.exclude(superato_il=None).values_list("tipo", flat=True)
    assert set(superati) == {"CONSUNTIVO", "DICHIARAZIONE"}


# --- Promemoria ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("distanza", "atteso"),
    [(-8, None), (-7, -7), (-2, -7), (-1, -1), (0, -1), (6, -1), (7, 7), (13, 7), (14, 14)],
)
def test_giorni_dei_promemoria(distanza, atteso):
    giorno = promemoria.giorno_dovuto(OGGI, OGGI + datetime.timedelta(days=distanza))
    assert giorno == (None if atteso is None else OGGI + datetime.timedelta(days=atteso))


def test_promemoria_una_volta_al_giusto_destinatario(
    crea_evento, capocampo, monkeypatch, django_capture_on_commit_callbacks
):
    arrivati = []
    monkeypatch.setattr(notifiche, "CANALI", [lambda u, a: arrivati.append(u.pk)])
    uno, due = capocampo(), capocampo()
    evento = crea_evento(uno, due, scadenza_preventivo=OGGI + datetime.timedelta(days=7))
    Evento.objects.update(creato_il=timezone.now() - datetime.timedelta(days=30))
    adesso = timezone.localtime().replace(hour=9)
    vera = timezone.localtime
    monkeypatch.setattr(timezone, "localtime", lambda v=None, *a: vera(v, *a) if v else adesso)

    def giro(giorni=0, ore=9):
        nonlocal adesso
        adesso = timezone.make_aware(
            datetime.datetime.combine(OGGI + datetime.timedelta(days=giorni), datetime.time(ore))
        )
        arrivati.clear()
        with django_capture_on_commit_callbacks(execute=True):
            promemoria.promemoria_scadenze()
        return set(arrivati)

    assert giro(ore=7) == set()
    assert giro() == {uno.pk, due.pk}  # senza compilatore: i capicampo
    assert giro() == giro(1) == set()
    indica_compilatore(evento, P, due.capo, utente=due)
    assert giro(6) == {due.pk}
    assert giro(7) == set()
    assert giro(14) == {due.pk} and giro(21) == {due.pk}
    invia(evento, P, utente=due)
    assert giro(28) == set()
