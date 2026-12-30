"""Operazioni contemporanee, con transazioni vere."""

import threading

import pytest
from django.core.exceptions import ValidationError
from django.db import connection

from timone.note_spese import transizioni
from timone.note_spese.models import AnnoNote, Impostazioni, NotaSpese, Stato

pytestmark = pytest.mark.django_db(transaction=True)


def insieme(*azioni) -> list[object]:
    """Esegue le azioni in parallelo, ognuna con la propria connessione."""
    via, esiti = threading.Barrier(len(azioni)), []

    def esegui(azione):
        try:
            via.wait()
            esiti.append(azione())
        except Exception as errore:
            esiti.append(errore)
        finally:
            connection.close()

    fili = [threading.Thread(target=esegui, args=(a,)) for a in azioni]
    for filo in fili:
        filo.start()
    for filo in fili:
        filo.join(timeout=30)
    return esiti


def test_invii_insieme_numeri_senza_buchi_ne_doppi(crea_nota, capo, anno_corrente):
    note = [crea_nota(capo) for _ in range(6)]
    esiti = insieme(*[lambda n=n: transizioni.invia(n, capo, dichiarazione=True) for n in note])
    assert not [e for e in esiti if isinstance(e, Exception)]
    numeri = sorted(NotaSpese.objects.values_list("numero", flat=True))
    assert numeri == [f"{anno_corrente}/{n:04d}" for n in range(1, 7)]


def test_la_stessa_nota_inviata_due_volte(crea_nota, capo):
    nota = crea_nota(capo)
    esiti = insieme(*[lambda: transizioni.invia(nota, capo, dichiarazione=True)] * 2)
    assert sum(isinstance(e, ValidationError) for e in esiti) == 1
    assert AnnoNote.objects.get().ultimo_numero == 1


def test_doppia_autorizzazione_insieme(crea_nota, capo, porta, nomina):
    Impostazioni.objects.create(regola="DOPPIA")
    lei, lui = nomina("IRO", "F"), nomina("IRO", "M")
    nota = porta(crea_nota(capo), capo, "APPROVATA")
    insieme(lambda: transizioni.autorizza(nota, lei), lambda: transizioni.autorizza(nota, lui))
    nota = NotaSpese.objects.get(pk=nota.pk)
    assert nota.stato == Stato.AUTORIZZATA and nota.autorizzazioni.count() == 2


def test_approvazione_e_rifiuto_insieme(crea_nota, capo, porta, segreteria):
    nota = porta(crea_nota(capo), capo, "IN_VERIFICA")
    esiti = insieme(
        lambda: transizioni.approva(nota, segreteria),
        lambda: transizioni.respingi(nota, segreteria, "x"),
    )
    assert sum(isinstance(e, ValidationError) for e in esiti) == 1
