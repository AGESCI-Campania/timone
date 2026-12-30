"""PDF: contenuto, peso, filigrana, dichiarazione, accesso ai file."""

import logging
import re

import pytest
from django.urls import reverse

from timone.bilanci import documenti, services, transizioni
from timone.bilanci.models import Bilancio, DocumentoGenerato, RigaPrimaNota
from timone.bilanci.voci import Causale
from timone.core.models import Storico
from timone.eventi import impostazioni
from timone.eventi.services import RegolaViolata

from .conftest import IBAN

P, C = "PREVENTIVO", "CONSUNTIVO"


@pytest.fixture
def testi(monkeypatch):
    """HTML dei PDF creati, senza passare dall'impaginazione."""
    creati = []
    originale = documenti.render_to_string

    def registra(modello, contesto):
        testo = originale(modello, contesto)
        creati.append(re.sub(r"<style>.*?</style>", "", testo, flags=re.S))
        return testo

    monkeypatch.setattr(documenti, "render_to_string", registra)
    return creati


@pytest.fixture
def iban_regione(segreteria):
    def salva(iban=IBAN):
        impostazioni.salva(
            intestatario="Regione di prova",
            url_buonacaccia="https://buonacaccia.net/event.aspx?e=",
            iban=iban,
            utente=segreteria,
        )

    return salva


@pytest.mark.parametrize("tipo", ["ross", "cfm-eg"])
def test_evento_grande_sotto_1_mb(al_consuntivo, tipo):
    evento, utente = al_consuntivo(tipo=tipo, titolo="Àèìòù " * 30)
    consuntivo = Bilancio.objects.get(evento=evento, fase=C)
    causali = list(Causale)
    RigaPrimaNota.objects.bulk_create(
        RigaPrimaNota(
            bilancio=consuntivo,
            descrizione=f"Riga {n} " + "materiale di ogni genere per il campo " * 4,
            costo_unitario_cent=12345 + n,
            quantita=3,
            importo_cent=(12345 + n) * 3,
            causale=causali[n % 14],
            conto="CB"[n % 2],
        )
        for n in range(services.RIGHE_MASSIME)
    )
    transizioni.invia(evento, C, utente=utente, iban=IBAN, intestatario="Persona Inventata")
    for documento in DocumentoGenerato.objects.filter(evento=evento):
        contenuto = documento.file.read()
        assert contenuto.startswith(b"%PDF-") and len(contenuto) < 1_000_000


def test_troppo_grande_non_si_invia(crea_evento, capocampo, monkeypatch):
    utente = capocampo()
    evento = crea_evento(utente)
    transizioni.indica_compilatore(evento, P, utente.capo, utente=utente)
    monkeypatch.setattr(documenti, "BYTE_MASSIMI", 100)
    with pytest.raises(RegolaViolata, match="1 MB"):
        transizioni.invia(evento, P, utente=utente)
    assert not Bilancio.objects.get(evento=evento, fase=P).inviato_il
    assert not DocumentoGenerato.objects.exists()


def test_filigrana_solo_in_anteprima(crea_evento, capocampo, testi):
    utente = capocampo()
    evento = crea_evento(utente)
    transizioni.indica_compilatore(evento, P, utente.capo, utente=utente)
    documenti.anteprima(Bilancio.objects.get(evento=evento, fase=P))
    transizioni.invia(evento, P, utente=utente)
    assert "BOZZA" in testi[0] and "BOZZA" not in testi[1]
    assert "2 - BILANCIO PREVENTIVO - Area Metodo" in testi[1]


def test_testo_dell_utente_protetto(crea_evento, capocampo, riga, testi):
    utente = capocampo()
    evento = crea_evento(utente)
    transizioni.indica_compilatore(evento, P, utente.capo, utente=utente)
    riga(evento, P, utente, descrizione='<img src="file:///etc/passwd">')
    documenti.anteprima(Bilancio.objects.get(evento=evento, fase=P))
    assert "<img" not in testi[0]


# --- Dichiarazione ---------------------------------------------------------------------------


def test_perdita_iban_a_mano_e_cifrato(al_consuntivo, riga, testi, caplog):
    caplog.set_level(logging.DEBUG)
    evento, utente = al_consuntivo()
    riga(evento, C, utente, 50)
    with pytest.raises(RegolaViolata, match="IBAN e intestatario"):
        transizioni.invia(evento, C, utente=utente)
    with pytest.raises(RegolaViolata, match="non è valido"):
        transizioni.invia(evento, C, utente=utente, iban="IT00", intestatario="X")
    transizioni.invia(evento, C, utente=utente, iban=IBAN, intestatario="Persona Inventata")
    consuntivo = Bilancio.objects.get(evento=evento, fase=C)
    assert IBAN not in consuntivo.iban_cifrato and consuntivo.iban_cifrato
    dichiarazione = testi[-1]
    assert "CHIEDONO" in dichiarazione and "50,00 €" in dichiarazione
    assert "IT60 X054 2811 1010 0000 0123 456" in dichiarazione
    assert "Persona Inventata" in dichiarazione
    assert DocumentoGenerato.objects.get(tipo="DICHIARAZIONE").riservato
    tracce = caplog.text + "".join(f"{v.descrizione}{v.dettagli}" for v in Storico.objects.all())
    assert IBAN not in tracce and "2811 1010" not in tracce


def test_avanzo_con_e_senza_iban_della_regione(
    al_consuntivo, quota, testi, segreteria, iban_regione, entra
):
    evento, utente = al_consuntivo(titolo="Route estiva")
    quota(evento, C, utente, numero=3, euro=10)
    transizioni.invia(evento, C, utente=utente)
    assert not DocumentoGenerato.objects.filter(tipo="DICHIARAZIONE").exists()
    client, indirizzo = entra(utente), reverse("bilanci:evento", args=[evento.pk])
    assert "manca l&#x27;IBAN della Regione" in client.get(indirizzo).text or (
        "manca l'IBAN della Regione" in client.get(indirizzo).text
    )
    with pytest.raises(RegolaViolata, match="Manca l'IBAN"):
        documenti.completa_dichiarazione(evento, utente=segreteria)
    iban_regione()
    client.post(reverse("bilanci:dichiarazione", args=[evento.pk]))
    documento = DocumentoGenerato.objects.get(tipo="DICHIARAZIONE")
    assert not documento.riservato
    testo = testi[-1]
    assert "SI IMPEGNANO" in testo and "30,00 €" in testo and "Regione di prova" in testo
    assert "Avanzo Route estiva – " in testo
    assert f"– Paese inventato – {utente.capo.nome_completo}»" in testo


def test_saldo_zero(al_consuntivo, testi):
    evento, utente = al_consuntivo()
    transizioni.invia(evento, C, utente=utente)
    assert "nulla da dare né da ricevere" in testi[-1]


# --- Accesso ai file -------------------------------------------------------------------------


def test_chi_scarica_i_documenti(al_consuntivo, riga, entra, crea_utente, segreteria):
    evento, utente = al_consuntivo()
    riga(evento, C, utente)
    transizioni.invia(evento, C, utente=utente, iban=IBAN, intestatario="Persona")
    indirizzi = {
        d.tipo: reverse("bilanci:documento", args=[evento.pk, d.pk])
        for d in DocumentoGenerato.objects.all()
    }
    attesi = (
        (utente, 200, 200),
        (segreteria, 200, 200),
        (crea_utente("IRO"), 200, 403),
        (crea_utente("RR"), 200, 403),
        (crea_utente(), 404, 404),
    )
    for chi, bilancio, dichiarazione in attesi:
        client = entra(chi)
        assert client.get(indirizzi[C]).status_code == bilancio
        assert client.get(indirizzi["DICHIARAZIONE"]).status_code == dichiarazione


def test_in_produzione_consegna_nginx(al_consuntivo, entra, settings):
    settings.DIETRO_PROXY = True
    evento, utente = al_consuntivo()
    documento = DocumentoGenerato.objects.get()
    risposta = entra(utente).get(reverse("bilanci:documento", args=[evento.pk, documento.pk]))
    assert risposta["X-Accel-Redirect"] == f"/protetti/{documento.file.name}"
    assert risposta.content == b"" and "no-store" in risposta["Cache-Control"]


def test_statistiche(al_consuntivo, riga, quota, segreteria, testi):
    evento, utente = al_consuntivo()
    quota(evento, C, utente, "BUONACACCIA", 10, 5, "B")
    quota(evento, C, utente, "CAMPO", 10, 2)
    riga(evento, C, utente, 7, "B12")
    services.salva_dati_segreteria(evento, {"annullamenti_cent": 4321}, utente=segreteria)
    consuntivo = Bilancio.objects.get(evento=evento, fase=C)
    contesto = documenti.contesto_statistiche(evento, consuntivo)
    # Nel modello le quote di BuonaCaccia sono contate due volte e la banca è ignorata: qui no
    assert sum(importo for _, importo in contesto["entrate"]) == 7000
    assert (contesto["costo_prima"], contesto["avanzo"]) == (700, 6300)
    documenti.pdf_statistiche(evento, consuntivo)
    assert "43,21 €" in testi[-1]
