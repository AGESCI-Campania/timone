"""Invio del bilancio e correzione dell'evento nello stesso momento, con transazioni vere."""

import threading
import time

import pytest
from django.db import connection, transaction

from timone.bilanci import documenti, transizioni
from timone.eventi import services as eventi
from timone.eventi.models import Evento, TipoEvento

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.mark.parametrize("operazione", ["invio", "dichiarazione"])
def test_la_segreteria_corregge_l_evento_mentre_si_genera_il_pdf(
    crea_evento, capocampo, segreteria, monkeypatch, operazione
):
    utente = capocampo()
    evento = crea_evento(utente)
    transizioni.indica_compilatore(evento, "PREVENTIVO", utente.capo, utente=utente)
    altro_tipo = TipoEvento.objects.exclude(pk=evento.tipo_id).filter(variante="METODO").first()
    in_corso, esiti = threading.Event(), {}

    def pdf_lento(*args, **kwargs):
        in_corso.set()
        time.sleep(1)  # il tempo di arrivare all'altro blocco
        return b"%PDF-finto"

    monkeypatch.setattr(documenti, "crea_pdf", pdf_lento)
    if operazione == "dichiarazione":
        monkeypatch.setattr(documenti, "manca_dichiarazione", lambda *a: True)

    def genera():
        if operazione == "invio":
            transizioni.invia(evento, "PREVENTIVO", utente=utente)
        else:
            documenti.completa_dichiarazione(evento, utente=segreteria)

    def correggi():
        in_corso.wait(10)
        with transaction.atomic():
            fresco = eventi.blocca(Evento.objects.get(pk=evento.pk))
            eventi.aggiorna_campi(fresco, {"tipo": altro_tipo}, utente=segreteria)

    def esegui(nome, azione):
        try:
            esiti[nome] = azione()
        except Exception as errore:
            esiti[nome] = errore
        finally:
            connection.close()

    fili = [threading.Thread(target=esegui, args=(f.__name__, f)) for f in (genera, correggi)]
    for filo in fili:
        filo.start()
    for filo in fili:
        filo.join(timeout=30)
    assert esiti == {"genera": None, "correggi": None}
