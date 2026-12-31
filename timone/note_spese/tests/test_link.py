"""Note compilate con il link, senza account."""

import datetime
import re

import pytest
from django.core import mail
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from timone.anagrafica.models import BeneficiarioEsterno
from timone.core.models import Impostazioni, Storico
from timone.eventi.models import Evento
from timone.note_spese import azioni, codice_fiscale, compilazione, inviti, link, transizioni
from timone.note_spese.interfacce import Persona
from timone.note_spese.models import LinkNota, NotaSpese, ProfiloPagamento, Stato

from .conftest import IBAN, categoria, file

FISCALE = "RSSMRA85T10A562S"  # esempio pubblico, non è di nessuno
EMAIL = "relatrice@example.org"

pytestmark = pytest.mark.django_db(transaction=False)


@pytest.fixture(autouse=True)
def subito(monkeypatch):
    """Nei test la transazione non si chiude mai: gli avvisi partono subito."""
    monkeypatch.setattr(link.transaction, "on_commit", lambda f: f())


@pytest.fixture
def esterna():
    return BeneficiarioEsterno.objects.create(nome="Maria", cognome="Rossi", email=EMAIL)


@pytest.fixture
def nota(esterna, segreteria, evento, centro):
    creata = compilazione.crea_nota(
        segreteria,
        evento=evento,
        incarico="Relatrice",
        centro=centro,
        persona=Persona(f"esterno-{esterna.pk}", "Rossi Maria"),
    )
    inviti.manda_link(creata, segreteria, EMAIL)
    return creata


def indirizzo(messaggio=None):
    testo = (messaggio or mail.outbox[-1]).body
    return re.search(r"/note-spese/link/\?chiave=\S+", testo)[0]


def codice_ricevuto():
    return re.search(r"^(\d{6})$", mail.outbox[-1].body, re.M)[1]


def url(nome, *args):
    return reverse(f"note_spese:{nome}", args=args)


@pytest.fixture
def ospite(nota):
    """Un browser entrato con il link."""
    browser = Client()
    assert browser.post(indirizzo(), {"informativa": "on"}).status_code == 302
    return browser


def compila(browser, nota):
    browser.post(url("dati_fiscali", nota.pk), {"codice_fiscale": FISCALE.lower()})
    browser.post(url("iban", nota.pk), {"iban": IBAN, "intestatario": "Maria Rossi"})
    voce = categoria("parcheggio")
    browser.post(
        url("nuova_riga", nota.pk, voce.pk),
        {"data": timezone.localdate().isoformat(), "importo": "40,00"},
    )
    riga = nota.righe.get()
    browser.post(url("carica", nota.pk), {"file": file(), "righe": [riga.pk]})
    return riga


@pytest.fixture
def inviata(ospite, nota):
    compila(ospite, nota)
    ospite.post(url("dettaglio", nota.pk), {"dichiarazione": "on"})
    nota.refresh_from_db()
    assert nota.stato == Stato.INVIATA
    return nota


# --- Codice fiscale -----------------------------------------------------------------------


def test_codice_fiscale():
    assert codice_fiscale.normalizza(" rssmra85t10 a562s ") == FISCALE
    for sbagliato in ("", "RSSMRA85T10A562X", "RSSMRA85T10A562", "1234567890123456", "ß" * 16):
        with pytest.raises(ValidationError):
            codice_fiscale.normalizza(sbagliato)
    quindici = "RSSMRA85T10A56N"  # omocodia: l'ultima cifra diventa una lettera
    assert codice_fiscale.normalizza(quindici + codice_fiscale.controllo(quindici))


# --- Mandare il link ------------------------------------------------------------------------


def test_dalla_pagina_nota_per_altri(entra, segreteria, esterna, evento, centro):
    Impostazioni.objects.create(pk=1, email_segreteria="segreteria@example.org")
    client = entra(segreteria)
    dati = {
        "persona": f"esterno-{esterna.pk}",
        "evento": evento.pk,
        "incarico": "Relatrice",
        "centro": centro.pk,
        "compila": "link",
        "messaggio": "Grazie!",
        "copia": "on",
    }
    client.post(url("nuova_per_altri"), dati)
    alla_persona, copia = mail.outbox
    assert (alla_persona.to, copia.to) == ([EMAIL], ["segreteria@example.org"])
    assert "Grazie!" in alla_persona.body
    assert indirizzo(alla_persona) == indirizzo(copia)
    nota = NotaSpese.objects.get()
    chiave = link.chiave(nota.link)
    assert not any(chiave in str(vars(s)) for s in Storico.objects.all())
    # Senza email da nessuna parte la nota non nasce
    BeneficiarioEsterno.objects.update(email="")
    risposta = client.post(url("nuova_per_altri"), dati)
    assert "nessuna email" in risposta.content.decode()
    assert NotaSpese.objects.count() == 1


def test_chi_ha_un_account_non_riceve_il_link(entra, segreteria, capo, evento, centro):
    entra(segreteria).post(
        url("nuova_per_altri"),
        {
            "persona": f"capo-{capo.capo_id}",
            "evento": evento.pk,
            "incarico": "Staff",
            "compila": "link",
        },
    )
    nota = NotaSpese.objects.get()
    assert not LinkNota.objects.exists()
    assert "manda-link" not in azioni.possibili(nota, segreteria)


def test_email_non_partita(nota, segreteria, monkeypatch):
    def guasto(*args, **kwargs):
        raise OSError("server spento")

    monkeypatch.setattr(link, "invia", guasto)
    with pytest.raises(ValidationError, match="non è partita"):
        inviti.manda_link(nota, segreteria, EMAIL)


def test_solo_la_segreteria_gestisce_il_link(nota, capo):
    ospite = link.Ospite(nota.link)
    for utente in (capo, ospite):
        for fai in (
            lambda u: inviti.manda_link(nota, u, "altri@example.org"),
            lambda u: inviti.annulla_link(nota, u),
            lambda u: inviti.verifica_identita(nota, u, "sono io"),
        ):
            with pytest.raises(PermissionDenied):
                fai(utente)


# --- Entrare --------------------------------------------------------------------------------


def test_aprire_il_link_non_basta(nota):
    browser = Client()
    dove = indirizzo()
    assert "Campo di prova" in browser.get(dove).content.decode()
    nota.link.refresh_from_db()
    assert nota.link.aperto_il is None
    assert browser.get(url("dettaglio", nota.pk)).status_code == 302
    browser.post(dove)  # senza informativa
    assert browser.get(url("dettaglio", nota.pk)).status_code == 302
    browser.post(dove, {"informativa": "on"})
    risposta = browser.get(url("dettaglio", nota.pk))
    assert risposta.status_code == 200
    assert "no-store" in risposta["Cache-Control"]


@pytest.mark.parametrize("prova", ["", "x", "1", "1-abc", "99-" + "a" * 64, "²-a", "9" * 40 + "-a"])
def test_chiavi_sbagliate(nota, prova):
    assert Client().get(url("entra"), {"chiave": prova}).status_code == 404


def test_link_nuovo_annullato_e_scaduto(nota, segreteria, ospite):
    vecchio = indirizzo()
    inviti.manda_link(nota, segreteria, EMAIL)
    assert Client().get(vecchio).status_code == 404
    assert ospite.get(url("dettaglio", nota.pk)).status_code == 302  # chiusa anche la pagina aperta
    nuovo = indirizzo()
    assert Client().get(nuovo).status_code == 200
    LinkNota.objects.update(scade_il=timezone.now() - datetime.timedelta(minutes=1))
    assert Client().get(nuovo).status_code == 404
    inviti.manda_link(nota, segreteria, EMAIL)
    inviti.annulla_link(nota, segreteria)
    assert Client().get(indirizzo()).status_code == 404


def test_uscire(ospite, nota):
    assert ospite.post(url("esci_dal_link")).status_code == 200
    assert ospite.get(url("dettaglio", nota.pk)).status_code == 302


def test_con_un_altro_account(nota, entra, capo):
    risposta = entra(capo).get(indirizzo())
    assert risposta.status_code == 403
    assert "Rossi" not in risposta.content.decode()


# --- Che cosa vede --------------------------------------------------------------------------


def test_solo_quella_nota(ospite, nota, crea_nota, capo):
    altra = crea_nota(capo)
    allegato = altra.allegati.get()
    for nome, args in (
        ("dettaglio", [altra.pk]),
        ("pdf", [altra.pk]),
        ("iban", [altra.pk]),
        ("allegato", [altra.pk, allegato.pk]),
    ):
        assert ospite.get(url(nome, *args)).status_code == 404, nome
    for nome in (
        "panoramica", "nuova", "nuova_per_altri", "nuovo_esterno", "profilo", "lavoro", "elenco",
        "anticipi", "nuovo_anticipo", "nuovo_evento", "chiusura", "impostazioni", "report",
    ):  # fmt: skip
        assert ospite.get(url(nome)).status_code == 302, nome
    assert ospite.get(url("testata", nota.pk)).status_code == 302
    for percorso in ("/anagrafica/", "/eventi/", "/profilo/"):
        assert ospite.get(percorso).status_code in (302, 404)


def test_ricerche(ospite, localita, capo):
    localita("Napoli")
    assert (
        "Napoli"
        in ospite.get(
            url("cerca", "localita"), {"campo": "partenza", "cerca_partenza": "nap"}
        ).content.decode()
    )
    for tipo, campo in (("capi", "passeggeri"), ("eventi", "evento"), ("beneficiari", "persona")):
        assert ospite.get(url("cerca", tipo), {"campo": campo}).status_code == 403


def test_viaggio_senza_nomi_dell_anagrafica(ospite, nota, localita, capo):
    voce = categoria("auto-andata-ritorno")
    pagina = ospite.get(url("nuova_riga", nota.pk, voce.pk)).content.decode()
    assert "passeggeri" not in re.findall(r'id="ricerca-(\w+)"', pagina)
    ospite.post(
        url("nuova_riga", nota.pk, voce.pk),
        {
            "data": timezone.localdate().isoformat(),
            "partenza": localita("Napoli").pk,
            "arrivo": localita("Roma").pk,
            "targa": "AA000AA",
            "altri": "Luca Verdi",
            "passeggeri": [f"capo-{capo.capo_id}"],
        },
    )
    assert [(p.nome, p.capo_id) for p in nota.righe.get().passeggeri.all()] == [
        ("Luca Verdi", None)
    ]


def test_iban_e_codice_fiscale_mai_in_chiaro(ospite, nota, esterna, segreteria, entra):
    compila(ospite, nota)
    nota.refresh_from_db()
    esterna.refresh_from_db()
    assert (nota._iban(), esterna.codice_fiscale) == (IBAN, FISCALE)
    for nome in ("dettaglio", "iban"):
        pagina = ospite.get(url(nome, nota.pk)).content.decode()
        assert IBAN not in pagina.replace(" ", "")
        assert FISCALE not in pagina
    assert not ProfiloPagamento.objects.exists()  # vale solo per questa nota
    # Il codice fiscale si scrive una volta sola
    with pytest.raises(ValidationError, match="c'è già"):
        inviti.salva_codice_fiscale(nota, link.Ospite(nota.link), FISCALE)
    assert FISCALE in entra(segreteria).get(url("dettaglio", nota.pk)).content.decode()


# --- Invio e codice ---------------------------------------------------------------------------


def test_senza_codice_fiscale_non_si_invia(ospite, nota):
    compila(ospite, nota)
    BeneficiarioEsterno.objects.update(codice_fiscale="")
    ospite.post(url("dettaglio", nota.pk), {"dichiarazione": "on"})
    nota.refresh_from_db()
    assert nota.stato == Stato.BOZZA


def test_invio_e_conferma(ospite, inviata, segreteria):
    assert (inviata.inviata_da, inviata.allegati.get().caricato_da) == (None, None)
    assert mail.outbox[-1].to == [EMAIL]
    assert mail.outbox[-1].subject.count("Conferma") == 1
    giusto = codice_ricevuto()
    assert not any(giusto in s.descrizione for s in Storico.objects.all())
    transizioni.prendi_in_carico(inviata, segreteria)
    with pytest.raises(ValidationError, match="identità"):
        transizioni.approva(inviata, segreteria)
    sbagliato = "000000" if giusto != "000000" else "111111"
    ospite.post(url("codice", inviata.pk), {"codice": sbagliato})
    assert inviti.da_verificare(NotaSpese.objects.get())
    ospite.post(url("codice", inviata.pk), {"codice": f" {giusto[:3]} {giusto[3:]}"})
    trovato = LinkNota.objects.get()
    assert (trovato.verifica, trovato.codice_impronta) == ("CODICE", "")
    assert transizioni.approva(inviata, segreteria).stato == Stato.APPROVATA
    assert mail.outbox[-1].to == [EMAIL]  # gli avvisi la raggiungono con il link
    assert Client().get(indirizzo()).status_code == 200


def test_dopo_l_invio_non_cambia_i_dati(ospite, inviata):
    ospite.post(url("iban", inviata.pk), {"iban": "DE89370400440532013000", "intestatario": "X"})
    inviata.refresh_from_db()
    assert inviata._iban() == IBAN
    assert ospite.get(url("dati_fiscali", inviata.pk)).status_code == 302


def test_tentativi_e_scadenza_del_codice(inviata):
    chi = link.Ospite(inviata.link)
    giusto = codice_ricevuto()
    for _ in range(inviti.TENTATIVI):
        with pytest.raises(ValidationError, match="non è giusto"):
            inviti.conferma_codice(inviata, chi, "sbagliato")
    with pytest.raises(ValidationError, match="non vale più"):
        inviti.conferma_codice(inviata, chi, giusto)
    inviti.manda_codice(inviata, chi)
    LinkNota.objects.update(codice_scade_il=timezone.now())
    with pytest.raises(ValidationError, match="non vale più"):
        inviti.conferma_codice(inviata, chi, codice_ricevuto())
    for _ in range(inviti.CODICI_ALL_ORA - 2):
        inviti.manda_codice(inviata, chi)
    with pytest.raises(ValidationError, match="Troppi codici"):
        inviti.manda_codice(inviata, chi)


def test_la_segreteria_verifica_in_un_altro_modo(inviata, segreteria):
    possibili = azioni.possibili(inviata, segreteria)
    assert {"manda-codice", "identita"} <= set(possibili)
    with pytest.raises(ValidationError, match="motivo"):
        inviti.verifica_identita(inviata, segreteria, "  ")
    inviti.verifica_identita(inviata, segreteria, "Telefonata")
    trovato = LinkNota.objects.get()
    assert trovato.verifica == "SEGRETERIA"
    voce = Storico.objects.get(azione="nota.identita")
    assert (voce.utente, "Telefonata" in voce.descrizione) == (segreteria, True)
    transizioni.prendi_in_carico(inviata, segreteria)
    transizioni.approva(inviata, segreteria)


def test_la_segreteria_non_conferma_con_il_codice(inviata, segreteria):
    """Il codice vale solo dalla pagina della persona."""
    with pytest.raises(PermissionDenied):
        inviti.conferma_codice(inviata, segreteria, codice_ricevuto())


def test_un_altra_casella_annulla_la_conferma(inviata, segreteria):
    inviti.conferma_codice(inviata, link.Ospite(inviata.link), codice_ricevuto())
    inviti.manda_link(inviata, segreteria, "altra@example.org")
    assert LinkNota.objects.get().da_verificare


def test_compilata_con_il_link_e_inviata_dalla_segreteria(ospite, nota, segreteria):
    """L'IBAN può averlo scritto chiunque avesse il link: serve comunque la conferma."""
    compila(ospite, nota)
    transizioni.invia(nota, segreteria, dichiarazione=True)
    transizioni.prendi_in_carico(nota, segreteria)
    with pytest.raises(ValidationError, match="identità"):
        transizioni.approva(nota, segreteria)


def test_link_mai_aperto_non_chiede_conferme(nota, segreteria):
    compilazione.imposta_iban(nota, segreteria, IBAN, "Maria Rossi")
    riga = compilazione.salva_spesa(
        nota,
        segreteria,
        categoria=categoria("parcheggio"),
        data=timezone.localdate(),
        importo=1000,
    )
    compilazione.carica(nota, segreteria, file(), [riga])
    transizioni.invia(nota, segreteria, dichiarazione=True)
    transizioni.prendi_in_carico(nota, segreteria)
    transizioni.approva(nota, segreteria)


def test_l_accesso_con_l_account_vale_come_conferma(crea_capo, crea_utente, segreteria, evento):
    """Invitato con il link, poi ha avuto un account: chi è lo dice l'accesso."""
    persona = crea_capo()
    nota = compilazione.crea_nota(
        segreteria, evento=evento, incarico="Staff", persona=Persona(f"capo-{persona.pk}", "")
    )
    inviti.manda_link(nota, segreteria, EMAIL)
    LinkNota.objects.update(aperto_il=timezone.now())
    utente = crea_utente(capo=persona)
    compilazione.imposta_iban(nota, utente, IBAN, "x")
    riga = compilazione.salva_spesa(
        nota, utente, categoria=categoria("parcheggio"), data=timezone.localdate(), importo=1000
    )
    compilazione.carica(nota, utente, file(), [riga])
    transizioni.invia(nota, utente, dichiarazione=True)
    assert LinkNota.objects.get().verifica == "ACCESSO"


def test_integrazione_con_il_link(ospite, inviata, segreteria):
    transizioni.prendi_in_carico(inviata, segreteria)
    riga = inviata.righe.get()
    transizioni.chiedi_integrazione(inviata, segreteria, riga, "Non si legge")
    assert "Non si legge" in mail.outbox[-1].body
    ospite.post(url("carica", inviata.pk), {"file": file(), "righe": [riga.pk]})
    ospite.post(url("azione", inviata.pk, "integra"))
    inviata.refresh_from_db()
    assert inviata.stato == Stato.IN_VERIFICA


def test_un_ospite_non_fa_azioni_della_segreteria(ospite, inviata):
    for nome in azioni.AZIONI:
        if nome != "annulla":
            ospite.post(url("azione", inviata.pk, nome), {"motivo": "x", "come": "x"})
    inviata.refresh_from_db()
    assert inviata.stato == Stato.INVIATA
    assert inviti.da_verificare(inviata)
    assert Evento.objects.count() == 1
