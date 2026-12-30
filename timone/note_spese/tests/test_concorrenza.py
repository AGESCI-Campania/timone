"""Operazioni contemporanee, con transazioni vere."""

import threading

import pytest
from django.core.exceptions import ValidationError
from django.db import connection
from django.utils import timezone

from timone.note_spese import anticipi, promemoria, transizioni
from timone.note_spese.models import AnnoNote, Anticipo, Impostazioni, NotaSpese, Stato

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
    Impostazioni.objects.create(pk=1, regola="DOPPIA")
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


# --- Anticipi


def test_versamento_registrato_due_volte(crea_anticipo, capo, nomina, segreteria):
    anticipo = crea_anticipo(capo, "AUTORIZZATO", firma=nomina("IRO", "F"))
    oggi = timezone.localdate()
    esiti = insieme(
        *[lambda: anticipi.eroga(anticipo, segreteria, data=oggi, riferimento="CRO")] * 2
    )
    assert sum(isinstance(e, ValidationError) for e in esiti) == 1


def test_restituzione_registrata_due_volte(crea_anticipo, capo, nomina, segreteria):
    anticipo = crea_anticipo(capo, "EROGATO", firma=nomina("IRO", "F"))
    oggi = timezone.localdate()
    esiti = insieme(
        *[
            lambda: anticipi.registra_restituzione(
                anticipo, segreteria, data=oggi, riferimento="CRO"
            )
        ]
        * 2
    )
    assert sum(isinstance(e, ValidationError) for e in esiti) == 1


def test_due_autorizzazioni_insieme_su_un_anticipo(crea_anticipo, capo, nomina):
    Impostazioni.objects.create(pk=1, regola="DOPPIA")
    lei, lui = nomina("IRO", "F"), nomina("IRO", "M")
    anticipo = crea_anticipo(capo, "APPROVATO")
    insieme(lambda: anticipi.autorizza(anticipo, lei), lambda: anticipi.autorizza(anticipo, lui))
    anticipo = Anticipo.objects.get()
    assert anticipo.stato == "AUTORIZZATO" and anticipo.autorizzazioni.count() == 2


def test_doppio_clic_su_autorizza_con_firma_doppia(crea_anticipo, capo, nomina):
    Impostazioni.objects.create(pk=1, regola="DOPPIA")
    lei, _ = nomina("IRO", "F"), nomina("IRO", "M")
    anticipo = crea_anticipo(capo, "APPROVATO")
    insieme(*[lambda: anticipi.autorizza(anticipo, lei)] * 2)
    anticipo = Anticipo.objects.get()
    assert anticipo.stato == "APPROVATO" and anticipo.autorizzazioni.count() == 1


def test_versamento_e_approvazione_della_nota_insieme(
    crea_anticipo, crea_nota, capo, porta, nomina, segreteria
):
    """O l'anticipo parte e la nota lo scala, o la nota è approvata e l'anticipo non parte."""
    anticipo = crea_anticipo(capo, "AUTORIZZATO", firma=nomina("IRO", "F"))
    nota = porta(crea_nota(capo), capo, "IN_VERIFICA")
    oggi = timezone.localdate()
    insieme(
        lambda: anticipi.eroga(anticipo, segreteria, data=oggi, riferimento="CRO"),
        lambda: transizioni.approva(nota, segreteria),
    )
    anticipo, nota = Anticipo.objects.get(), NotaSpese.objects.get()
    assert nota.stato == Stato.APPROVATA
    if anticipo.stato == "EROGATO":
        assert anticipo.nota == nota and anticipo.scalato == 40_00
    else:
        assert anticipo.stato == "AUTORIZZATO" and anticipo.nota is None


def test_due_note_non_scalano_lo_stesso_anticipo(
    crea_anticipo, crea_nota, capo, porta, nomina, segreteria
):
    crea_anticipo(capo, "EROGATO", firma=nomina("IRO", "F"), importo=60_00)
    note = [porta(crea_nota(capo), capo, "IN_VERIFICA") for _ in range(2)]
    insieme(*[lambda n=n: transizioni.approva(n, segreteria) for n in note])
    assert sum(anticipi.conto(n).anticipo for n in NotaSpese.objects.all()) == 60_00


# --- Avvisi periodici


def test_due_scheduler_mandano_un_solo_avviso(crea_nota, capo, e_il, mailoutbox):
    e_il(2027, 2, 1)
    crea_nota(capo)
    e_il(2027, 3, 1)
    insieme(*[promemoria.promemoria] * 3)
    assert [m.to for m in mailoutbox] == [[capo.email]]


def test_due_scheduler_mandano_un_solo_riepilogo(crea_anticipo, capo, segreteria, e_il, mailoutbox):
    e_il(2027, 3, 1)  # lunedì
    crea_anticipo(capo)
    insieme(*[promemoria.riepilogo] * 3)
    assert [m.to for m in mailoutbox] == [[segreteria.email]]
