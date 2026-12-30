"""Collegamenti con avvisi, pagina iniziale e conservazione dei dati."""

import json

from timone.anagrafica.anonimizzazione import anonimizza, trattenuto
from timone.core import canali, cose_da_fare
from timone.core.models import IscrizionePush
from timone.note_spese import compilazione, transizioni
from timone.note_spese.models import ProfiloPagamento

from .conftest import IBAN


def _voci(utente) -> set[str]:
    return {c.etichetta for c in cose_da_fare.per(utente)}


def test_il_motivo_va_nell_email_ma_non_nella_notifica(
    crea_nota, capo, porta, segreteria, mailoutbox, monkeypatch, django_capture_on_commit_callbacks
):
    inviate = []
    monkeypatch.setattr(canali, "push_configurate", lambda: True)
    monkeypatch.setattr(canali, "_spedisci", lambda iscrizione, testo: inviate.append(testo))
    capo.push_attive = True
    capo.save()
    IscrizionePush.objects.create(
        utente=capo, endpoint="https://fcm.googleapis.com/x", p256dh="a", auth="b"
    )
    nota = porta(crea_nota(capo), capo, "IN_VERIFICA", segreteria)
    mailoutbox.clear()
    inviate.clear()
    with django_capture_on_commit_callbacks(execute=True):
        transizioni.respingi(nota, segreteria, "Scontrino della farmacia")
    assert any("farmacia" in m.body for m in mailoutbox)
    assert inviate and all("farmacia" not in json.loads(t)["testo"] for t in inviate)


def test_cose_da_fare_per_ruolo(crea_nota, capo, porta, segreteria, nomina):
    incaricata = nomina("IRO", "F")
    nota = crea_nota(capo)
    assert "Le tue note ancora in bozza" in _voci(capo)
    nota = porta(nota, capo, "APPROVATA", segreteria)
    assert "Note spese da autorizzare" in _voci(incaricata)
    assert "Note spese da autorizzare" not in _voci(capo) | _voci(segreteria)
    transizioni.autorizza(nota, incaricata)
    assert "Note spese da pagare" in _voci(segreteria)


def test_chi_ha_note_inviate_resta_identificabile(crea_nota, capo, porta):
    nota = crea_nota(capo)
    assert not trattenuto(capo.capo)  # una bozza non è un documento contabile
    porta(nota, capo, "INVIATA")
    assert trattenuto(capo.capo)


def test_l_anonimizzazione_toglie_l_iban_del_profilo(capo):
    persona = capo.capo
    compilazione.salva_profilo(capo, IBAN, "Prova", di={"capo_id": persona.pk})
    type(persona).objects.filter(pk=persona.pk).update(attivo=False)
    assert anonimizza(persona)
    assert not ProfiloPagamento.objects.filter(capo=persona).exists()
