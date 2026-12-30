"""Firme e IBAN: ciò che non si può fare al posto di altri e ciò che non resta nel browser."""

import io

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.urls import reverse
from PIL import Image

from timone.accounts.models import Ruolo
from timone.eventi import services as eventi
from timone.eventi.models import Evento
from timone.note_spese import (
    anticipi,
    azioni,
    compilazione,
    giustificativi,
    ricerca,
    transizioni,
)
from timone.note_spese.models import Impostazioni, NotaSpese, Stato

from .conftest import IBAN, file

pytestmark = pytest.mark.django_db


def _anche(utente, tipo):
    Ruolo.objects.create(utente=utente, tipo=tipo, origine="SESTANTE")


def test_una_persona_sola_non_da_le_due_firme(entra, crea_nota, capo, porta, nomina):
    """Un Incaricato che è anche in segreteria può usare Timone al posto dell'altro, non firmare."""
    Impostazioni.objects.create(pk=1, regola="DOPPIA")
    lei, lui = nomina("IRO", "F"), nomina("IRO", "M")
    _anche(lei, "SEGRETERIA")
    nota = porta(crea_nota(capo), capo, "APPROVATA")
    transizioni.autorizza(nota, lei)
    client = entra(lei)
    client.post("/accessi/impersona/", {"user_pk": lui.pk})
    for azione in ("autorizza", "rimanda"):
        client.post(reverse("note_spese:azione", args=[nota.pk, azione]), {"motivo": "x"})
    nota = NotaSpese.objects.get(pk=nota.pk)
    assert nota.stato == Stato.APPROVATA and nota.autorizzazioni.count() == 1
    lui.utente_reale = lei
    with pytest.raises(PermissionDenied):
        transizioni.autorizza(nota, lui)


def test_l_amministratore_che_impersona_puo_autorizzare(
    crea_nota, crea_utente, capo, porta, nomina
):
    """Potrebbe farlo comunque con il proprio account (§ 8)."""
    lui = nomina("IRO", "M")
    lui.utente_reale = crea_utente("ADMIN")
    nota = porta(crea_nota(capo), capo, "APPROVATA")
    assert transizioni.autorizza(nota, lui).stato == Stato.AUTORIZZATA


def test_le_pagine_con_l_iban_non_restano_nel_browser(
    entra, crea_nota, capo, porta, nomina, segreteria
):
    bozza = crea_nota(capo)
    client = entra(capo)
    pagine = [
        client.get(reverse("note_spese:profilo")),
        client.get(reverse("note_spese:iban", args=[bozza.pk])),
    ]
    nota = porta(crea_nota(capo), capo, "AUTORIZZATA", nomina("IRO", "F"))
    pagine.append(entra(segreteria).get(reverse("note_spese:azione", args=[nota.pk, "pagamento"])))
    for pagina in pagine:
        assert pagina.status_code == 200
        assert "no-store" in pagina.headers.get("Cache-Control", "")


def test_immagini_con_troppi_pixel():
    """Pochi kilobyte che aperti occuperebbero centinaia di megabyte."""
    uscita = io.BytesIO()
    Image.new("L", (11_000, 11_000)).save(uscita, format="PNG")
    assert len(uscita.getvalue()) < 1024 * 1024
    with pytest.raises(ValidationError):
        giustificativi.prepara(file(uscita.getvalue(), "foto.png"))


def test_la_nota_non_resta_su_un_evento_appena_unito(crea_nota, capo, segreteria, evento, centro):
    """Il modulo era aperto quando la segreteria ha unito l'evento a un altro."""
    nota = crea_nota(capo)
    origine = eventi.crea_provvisorio("Provvisorio", utente=capo)
    eventi.unisci(origine, evento, utente=segreteria)
    with pytest.raises(ValidationError):
        crea_nota(capo, evento=origine)
    with pytest.raises(ValidationError):
        compilazione.modifica_testata(nota, capo, evento=origine, incarico="Staff", centro=centro)


def test_le_ricerche_all_estero_hanno_un_limite(entra, capo, monkeypatch):
    """Una persona sola non esaurisce la quota giornaliera del servizio."""
    fatte = []
    monkeypatch.setattr(ricerca, "cerca_estero", lambda testo: fatte.append(testo) or [])
    client = entra(capo)
    indirizzo = reverse("note_spese:cerca_estero") + "?campo=partenza"
    for _ in range(40):
        risposta = client.post(indirizzo, {"cerca_partenza": "Parigi"})
    assert len(fatte) == 30 and "Troppe ricerche" in risposta.content.decode()


def test_chi_impersona_non_autorizza_nemmeno_gli_anticipi(crea_anticipo, capo, nomina, segreteria):
    lui = nomina("IRO", "M")
    anticipo = crea_anticipo(capo, "APPROVATO")
    lui.utente_reale = segreteria
    assert azioni.possibili_anticipo(anticipo, lui) == []
    with pytest.raises(PermissionDenied):
        anticipi.autorizza(anticipo, lui)
    with pytest.raises(PermissionDenied):
        anticipi.rimanda(anticipo, lui, "x")


def test_le_pagine_degli_anticipi_con_l_iban_non_restano_nel_browser(
    entra, crea_anticipo, capo, nomina, segreteria
):
    da_versare = crea_anticipo(capo, "AUTORIZZATO", firma=nomina("IRO", "F"))
    in_verifica = crea_anticipo(capo, "IN_VERIFICA")
    client = entra(segreteria)
    pagine = [
        client.get(reverse("note_spese:azione_anticipo", args=[da_versare.pk, "eroga"])),
        client.get(reverse("note_spese:iban_anticipo", args=[in_verifica.pk])),
        entra(capo).get(reverse("note_spese:nuovo_anticipo")),
    ]
    for pagina in pagine:
        assert pagina.status_code == 200
        assert "no-store" in pagina.headers.get("Cache-Control", "")


def test_l_anticipo_non_si_chiede_per_un_evento_unito(capo, evento, segreteria):
    resta = Evento.objects.create(titolo="Quello giusto", dal=evento.dal, al=evento.al)
    Evento.objects.filter(pk=evento.pk).update(convalidato=False)
    eventi.unisci(evento, resta, utente=segreteria)
    with pytest.raises(ValidationError, match="unito"):
        anticipi.richiedi(capo, evento=evento, importo=100, scopo="x", valore_iban=IBAN)


def test_l_unione_di_due_eventi_porta_gli_anticipi(crea_anticipo, capo, evento, segreteria):
    anticipo = crea_anticipo(capo)
    resta = Evento.objects.create(titolo="Quello giusto", dal=evento.dal, al=evento.al)
    Evento.objects.filter(pk=evento.pk).update(convalidato=False)
    eventi.unisci(evento, resta, utente=segreteria)
    anticipo.refresh_from_db()
    assert anticipo.evento == resta
