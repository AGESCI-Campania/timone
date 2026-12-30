"""Pagine: permessi, compilazione dal browser, CSP."""

import re

import pytest
from django.urls import reverse

from timone.bilanci import ganci, transizioni
from timone.bilanci.models import Bilancio, DatiSegreteria, FondoGestione, RigaPrimaNota
from timone.centri.models import CentroDiCosto
from timone.eventi import services as eventi
from timone.eventi.models import TipoEvento

from .conftest import IBAN

P, C = "PREVENTIVO", "CONSUNTIVO"


def url(nome, *args):
    return reverse(f"bilanci:{nome}", args=args)


def test_lettura_per_ruolo(crea_evento, capocampo, crea_utente, entra, client):
    centro = CentroDiCosto.objects.create(codice="X", nome="Centro")
    utente, delegato = capocampo(), capocampo()
    evento = crea_evento(utente, centro=centro)
    eventi.delega(evento, delegato.capo, utente=utente)
    assert client.get(url("elenco")).status_code == 302
    lettori = [
        utente,
        delegato,
        *(crea_utente(r) for r in ("IRO", "RR", "SEGRETERIA", "ADMIN")),
        crea_utente("INCARICATO_CDC", centro=centro),
    ]
    dati = {"descrizione": "x", "costo_unitario_cent": "1", "quantita": "1", "causale": "B11"}
    for chi in lettori:
        c = entra(chi)
        assert "Campo di prova" in c.get(url("elenco")).text
        assert c.get(url("evento", evento.pk)).status_code == 200
        assert c.get(url("fase", evento.pk, "preventivo")).status_code == 200
        c.post(url("riga_nuova", evento.pk, "preventivo"), dati)
    assert not RigaPrimaNota.objects.exists()  # nessuno è compilatore
    for chi in (crea_utente(), crea_utente("REDAZIONE_NEWSLETTER")):
        c = entra(chi)
        assert c.get(url("elenco")).status_code == 403
        for pagina in ("evento", "statistiche_evento"):
            assert c.get(url(pagina, evento.pk)).status_code in (403, 404)
        assert c.get(url("fase", evento.pk, "preventivo")).status_code == 404
        assert "Eventi e bilanci" not in c.get("/").text


@pytest.mark.parametrize("ruolo", ["IRO", "RR", None])
def test_pagine_della_segreteria(crea_evento, crea_utente, entra, ruolo):
    evento = crea_evento()
    c = entra(crea_utente(*([ruolo] if ruolo else [])))
    for indirizzo in (
        url("fondi"),
        url("statistiche"),
        url("statistiche_evento", evento.pk),
        url("statistiche_pdf", evento.pk),
    ):
        assert c.get(indirizzo).status_code == 403
    assert c.post(url("riapri", evento.pk, "preventivo"), {"motivo": "x"}).status_code == 403


def test_percorso_completo_dal_browser(crea_evento, capocampo, entra):
    utente = capocampo()
    evento = crea_evento(utente, localita="")
    c, pk = entra(utente), evento.pk
    c.post(url("compilatore", pk, "preventivo"), {"capo": utente.capo_id})
    pagina = c.get(url("fase", pk, "preventivo"))
    assert "Aggiungi una spesa" in pagina.text and "Da completare" in pagina.text
    dati = {
        "tipo": evento.tipo_id,
        "dal": "2026-08-01",
        "al": "2026-08-08",
        "localita": "Paese",
    }
    c.post(url("dati_evento", pk, "preventivo"), dati)
    spesa = {
        "descrizione": "Pane",
        "costo_unitario_cent": "2,50",
        "quantita": "1,5",
        "causale": "B23",
    }
    risposta = c.post(url("riga_nuova", pk, "preventivo"), spesa, follow=True)
    riga = RigaPrimaNota.objects.get()
    assert riga.importo_cent == 375 and "3,75 €" in risposta.text
    c.post(url("riga", pk, "preventivo", riga.pk), {**spesa, "quantita": "2"})
    riga.refresh_from_db()
    assert riga.importo_cent == 500
    sbagliata = c.post(url("riga_nuova", pk, "preventivo"), {**spesa, "costo_unitario_cent": "2.5"})
    assert "Importo non valido" in sbagliata.text and 'id="prima-nota"' in sbagliata.text
    entrate = {"CAMPO-numero": "10", "CAMPO-quota_cent": "12", "ALTRE_1-cassa_cent": "3"}
    assert "Specifica di quale" in c.post(url("entrate", pk, "preventivo"), entrate).text
    c.post(url("entrate", pk, "preventivo"), {**entrate, "ALTRE_1-descrizione": "Dono"})
    assert "118,00 €" in c.get(url("invia", pk, "preventivo")).text
    assert c.get(url("anteprima", pk, "preventivo"))["Content-Type"] == "application/pdf"
    risposta = c.post(url("invia", pk, "preventivo"), follow=True)
    assert "Preventivo inviato" in risposta.text
    assert c.get(url("anteprima", pk, "preventivo")).status_code == 404
    c.post(url("togli_riga", pk, "preventivo", riga.pk))
    assert RigaPrimaNota.objects.exists()


def test_consuntivo_in_perdita_chiede_l_iban(al_consuntivo, riga, entra):
    evento, utente = al_consuntivo()
    riga(evento, C, utente, 20)
    c, indirizzo = entra(utente), url("invia", evento.pk, "consuntivo")
    assert "IBAN su cui ricevere" in c.get(indirizzo).text
    c.post(indirizzo, {"iban": "IT00", "intestatario": "Persona"})
    assert not Bilancio.objects.get(evento=evento, fase=C).inviato_il
    c.post(indirizzo, {"iban": IBAN, "intestatario": "Persona"})
    assert Bilancio.objects.get(evento=evento, fase=C).inviato_il
    pagina = c.get(url("evento", evento.pk)).text
    assert IBAN not in pagina and IBAN not in c.get(url("fase", evento.pk, "consuntivo")).text


def test_consuntivo_chiuso_prima_del_preventivo(crea_evento, capocampo, entra):
    utente = capocampo()
    evento = crea_evento(utente)
    c = entra(utente)
    assert c.get(url("fase", evento.pk, "consuntivo")).status_code == 302
    assert c.get(url("fase", evento.pk, "altro")).status_code == 404


def test_delega_dalla_pagina(crea_evento, capocampo, crea_capo, entra, segreteria):
    utente, delegato = capocampo(), crea_capo()
    evento = crea_evento(utente)
    dati = {"codice": delegato.codice_socio, "cognome": "Sbagliato"}
    c = entra(utente)
    assert "Nessun capo" in c.post(url("delega", evento.pk), dati, follow=True).text
    dati["cognome"] = delegato.cognome.lower()
    c.post(url("delega", evento.pk), dati)
    assert "Vale dal primo accesso" in c.get(url("evento", evento.pk)).text
    # La ricerca per codice socio è solo per i capicampo
    assert entra(segreteria).post(url("delega", evento.pk), dati).status_code == 403


def test_elenco_filtrato(crea_evento, al_consuntivo, segreteria, entra):
    crea_evento(titolo="Ancora fermo")
    al_consuntivo(titolo="Avviato")
    c = entra(segreteria)
    testo = c.get(url("elenco"), {"stato": "CONSUNTIVO_DA_COMPILARE"}).text
    assert "Avviato" in testo and "Ancora fermo" not in testo
    testo = c.get(url("elenco"), {"stato": "PREVENTIVO_DA_COMPILARE", "cerca": "fermo"}).text
    assert "Ancora fermo" in testo and "Avviato" not in testo
    assert c.get(url("elenco"), {"stato": "RITARDO", "anno": "²"}).status_code == 200


def test_segreteria_fondi_statistiche_e_note(
    al_consuntivo, riga, segreteria, entra, monkeypatch, crea_utente
):
    evento, utente = al_consuntivo(titolo="Route")
    riga(evento, C, utente, 20)
    transizioni.invia(evento, C, utente=utente, iban=IBAN, intestatario="Persona")
    c = entra(segreteria)
    tipo = TipoEvento.objects.get(codice="cfa")
    c.post(url("fondi"), {f"tipo-{tipo.pk}": "15"})
    assert FondoGestione.objects.get().importo_cent == 1500
    assert "-20,00 €" in c.get(url("statistiche")).text
    c.post(url("statistiche_evento", evento.pk), {"annullamenti_cent": "7,5"})
    assert DatiSegreteria.objects.get().annullamenti_cent == 750
    assert "7,50" in c.get(url("statistiche_evento", evento.pk)).text
    assert c.get(url("statistiche_pdf", evento.pk)).content.startswith(b"%PDF")
    monkeypatch.setattr(ganci, "NOTE_LIQUIDATE", [lambda e: 9999])
    assert "99,99 €" in c.get(url("evento", evento.pk)).text
    assert "99,99 €" not in entra(crea_utente("IRO")).get(url("evento", evento.pk)).text


def test_niente_codice_inline_ne_sigle(al_consuntivo, riga, segreteria, entra, capocampo):
    evento, utente = al_consuntivo()
    riga(evento, C, utente)
    pagine = [url("elenco"), url("evento", evento.pk), url("fase", evento.pk, "consuntivo")]
    pagine_segreteria = [
        *pagine,
        url("fondi"),
        url("statistiche"),
        url("statistiche_evento", evento.pk),
        *(reverse(f"eventi:{n}") for n in ("nuovo", "carica", "da_convalidare", "tipi")),
    ]
    for chi, elenco in ((utente, pagine), (segreteria, pagine_segreteria)):
        c = entra(chi)
        for pagina in elenco:
            testo = c.get(pagina).text
            corpo = testo[testo.index("<main") : testo.index("</main>")]
            assert not re.search(r"<style|<script|\sstyle=|\son[a-z]+=", corpo), pagina
            visibile = re.sub(r"<[^>]+>", " ", corpo)
            assert not re.search(r"\b(IRO|RR|CDC|FOCA|D-\d\d)\b", visibile), pagina
            assert "{#" not in testo and "{%" not in testo
