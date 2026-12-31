"""Le pagine, come le usa chi compila e chi verifica."""

import pytest
from django.urls import reverse
from django.utils import timezone

from timone.eventi.models import Evento
from timone.note_spese.models import CategoriaSpesa, Impostazioni, NotaSpese, Stato

from .conftest import IBAN, categoria, file


def url(nome, *args):
    return reverse(f"note_spese:{nome}", args=args)


def test_un_capo_compila_e_invia(capo, evento, centro, entra, localita, crea_capo):
    client, oggi = entra(capo), timezone.localdate().isoformat()
    napoli, roma, amico = localita("Napoli"), localita("Roma"), crea_capo(cognome="Passeggera")
    assert client.get(url("nuova")).status_code == 200

    trovati = client.get(url("cerca", "eventi"), {"campo": "evento", "cerca_evento": "prova"})
    assert "Campo di prova" in trovati.content.decode()
    client.post(url("nuova"), {"evento": evento.pk, "incarico": "Staff", "centro": centro.pk})
    nota = NotaSpese.objects.get()
    pk = nota.pk

    client.post(url("iban", pk), {"iban": IBAN, "intestatario": "Io", "anche_profilo": "on"})
    assert client.get(url("scegli_categoria", pk)).status_code == 200

    voce = categoria("auto-andata-ritorno").pk
    assert client.get(url("nuova_riga", pk, voce)).status_code == 200
    senza = client.post(url("nuova_riga", pk, voce), {"data": oggi, "targa": "AA000AA"})
    assert "sceglilo dall&#x27;elenco" in senza.content.decode()
    dati = {
        "data": oggi,
        "targa": "AA000AA",
        "partenza": napoli.pk,
        "arrivo": roma.pk,
        "passeggeri": [f"capo-{amico.pk}"],
        "altri": "Ospite Uno",
    }
    assert client.post(url("nuova_riga", pk, voce), dati).status_code == 302
    andata = nota.righe.get()
    assert andata.importo == 40_00 and andata.occupanti == 3
    assert client.get(url("riga", pk, andata.pk)).status_code == 200
    assert client.get(url("ritorno", pk, andata.pk)).status_code == 200
    client.post(url("ritorno", pk, andata.pk), {"data": oggi})
    assert nota.righe.count() == 2

    voce = categoria("vitto").pk
    dati = {"data": oggi, "importo": "12,50", "descrizione": "Pranzo"}
    risposta = client.post(url("nuova_riga", pk, voce), dati)
    vitto = nota.righe.get(categoria=voce)
    assert risposta.url == url("carica", pk) + f"?riga={vitto.pk}"
    assert client.get(risposta.url).status_code == 200
    client.post(url("carica", pk), {"file": file(), "righe": [vitto.pk]})
    assert vitto.allegati.count() == 1

    pagina = client.get(url("dettaglio", pk)).content.decode()
    assert "92,50 €" in pagina and "Passeggera" in pagina
    client.post(url("dettaglio", pk), {})
    assert NotaSpese.objects.get().stato == Stato.BOZZA  # senza dichiarazione non parte
    client.post(url("dettaglio", pk), {"dichiarazione": "on"})
    assert NotaSpese.objects.get().stato == Stato.INVIATA
    assert client.get(url("pdf", pk))["Content-Type"] == "application/pdf"
    assert client.get(url("panoramica")).status_code == 200


def test_verifica_autorizzazione_e_pagamento(crea_nota, capo, entra, segreteria, nomina, porta):
    iro = nomina("IRO", "F")
    nota = porta(crea_nota(capo), capo, "INVIATA")
    pk, riga = nota.pk, nota.righe.get()

    def fai(utente, nome, **dati):
        client = entra(utente)
        assert client.get(url("azione", pk, nome)).status_code == 200, nome
        risposta = client.post(url("azione", pk, nome), dati)
        assert risposta.status_code == 302, risposta.context["form"].errors
        return NotaSpese.objects.get(pk=pk).stato

    assert entra(segreteria).get(url("lavoro")).status_code == 200
    assert fai(segreteria, "prendi-in-carico") == "IN_VERIFICA"
    client = entra(segreteria)
    assert client.get(url("correggi", pk, riga.pk)).status_code == 200
    client.post(url("correggi", pk, riga.pk), {"importo": "35,00", "motivo": "Quota"})
    assert client.get(url("dettaglio", pk)).status_code == 200
    assert client.get(url("iban", pk)).status_code == 200
    assert fai(segreteria, "richiesta-conferma", riga=riga.pk, motivo="Ridotto") == "DA_CONFERMARE"
    assert fai(capo, "conferma") == "IN_VERIFICA"
    assert fai(segreteria, "approva") == "APPROVATA"
    assert entra(iro).get(url("lavoro")).status_code == 200
    assert fai(iro, "rimanda", motivo="Rivedere") == "IN_VERIFICA"
    assert fai(segreteria, "approva") == "APPROVATA"
    assert fai(iro, "autorizza") == "AUTORIZZATA"
    assert IBAN in entra(segreteria).get(url("azione", pk, "pagamento")).content.decode()
    oggi = timezone.localdate().isoformat()
    assert fai(segreteria, "pagamento", data=oggi, riferimento="CRO 1") == "LIQUIDATA"
    # Azione non più possibile: messaggio, nessun errore
    assert entra(iro).post(url("azione", pk, "autorizza")).status_code == 302


def test_le_pagine_della_segreteria(crea_nota, segreteria, capo, evento, entra):
    client = entra(segreteria)
    for nome in (
        "elenco",
        "nuova_per_altri",
        "nuovo_esterno",
        "nuovo_evento",
        "chiusura",
    ):
        assert client.get(url(nome)).status_code == 200, nome
    risposta = client.post(url("nuovo_esterno"), {"nome": "Persona", "cognome": "Esterna"})
    chiave = risposta.url.split("persona=")[1]
    assert "Esterna" in client.get(risposta.url).content.decode()
    client.post(
        url("nuova_per_altri"),
        {"persona": chiave, "evento": evento.pk, "incarico": "x", "compila": "segreteria"},
    )
    assert NotaSpese.objects.get().esterno is not None
    filtro = {"cerca": "esterna", "stato": "BOZZA", "anno": "2027", "centro": "abc"}
    assert client.get(url("elenco"), filtro).status_code == 200


def test_evento_creato_da_un_capo_poi_convalidato_o_unito(capo, segreteria, evento, entra):
    client, oggi = entra(capo), timezone.localdate().isoformat()
    risposta = client.post(url("nuovo_evento"), {"titolo": "Mio evento", "dal": oggi})
    nuovo = Evento.objects.get(titolo="Mio evento")
    assert not nuovo.convalidato and risposta.url.endswith(f"?evento={nuovo.pk}")
    assert "Mio evento" in client.get(risposta.url).content.decode()
    client = entra(segreteria)
    pagina = reverse("eventi:unisci", args=[nuovo.pk])
    assert client.get(pagina).status_code == 200
    client.post(pagina, {"destinazione": evento.pk})
    nuovo.refresh_from_db()
    assert nuovo.unito_a == evento


@pytest.mark.parametrize(
    ("ruolo", "nomi_permessi"),
    [
        (None, set()),
        ("IRO", {"impostazioni", "elenco"}),
        ("RR", set()),
        ("SEGRETERIA", {"elenco", "chiusura", "nuova_per_altri", "nuovo_esterno", "lavoro"}),
        ("ADMIN", {
            "elenco", "chiusura", "nuova_per_altri", "nuovo_esterno", "lavoro",
            "impostazioni", "nuova_categoria", "nuova_tariffa",
        }),
    ],
)  # fmt: skip
def test_pagine_per_ruolo(ruolo, nomi_permessi, crea_utente, entra):
    client = entra(crea_utente(*([ruolo] if ruolo else [])))
    for nome in (
        "chiusura", "nuova_per_altri", "nuovo_esterno", "lavoro", "impostazioni",
        "nuova_categoria", "nuova_tariffa",
    ):  # fmt: skip
        atteso = 200 if nome in nomi_permessi else 403
        assert client.get(url(nome)).status_code == atteso, nome


def test_un_altro_capo_non_vede_ne_tocca(crea_nota, capo, crea_utente, entra):
    nota = crea_nota(capo)
    client = entra(crea_utente())
    riga = nota.righe.get().pk
    for indirizzo in (
        url("dettaglio", nota.pk),
        url("pdf", nota.pk),
        url("iban", nota.pk),
        url("testata", nota.pk),
        url("carica", nota.pk),
        url("riga", nota.pk, riga),
        url("azione", nota.pk, "annulla"),
    ):
        assert client.get(indirizzo).status_code == 404, indirizzo
    assert client.post(url("elimina_riga", nota.pk, riga)).status_code == 404
    parametri = {"campo": "persona", "cerca_persona": "ab"}
    assert client.get(url("cerca", "beneficiari"), parametri).status_code == 403


def test_senza_accesso_si_va_al_login(client, db):
    assert client.get(url("panoramica")).status_code == 302


def test_impostazioni_dell_amministratore(crea_utente, entra):
    client = entra(crea_utente("ADMIN"))
    client.post(url("impostazioni"), {"regola": "DOPPIA"})
    assert (Impostazioni.correnti().regola, Impostazioni.correnti().originali) == ("DOPPIA", False)
    dati = {"nome": "Noleggio", "calcolo": "DOCUMENTO", "ordine": 5, "attiva": "on"}
    assert client.post(url("nuova_categoria"), dati).status_code == 302
    assert CategoriaSpesa.objects.filter(nome="Noleggio").exists()
    sovrapposta = {"fascia": "BREVE", "centesimi_km": 33, "dal": "2027-01-01"}
    assert client.post(url("nuova_tariffa"), sovrapposta).status_code == 200


def test_localita_estera_dalla_pagina(capo, entra):
    risposta = entra(capo).post(
        url("cerca_estero") + "?campo=partenza", {"cerca_partenza": "Parigi"}
    )
    assert "non è ancora attivo" in risposta.content.decode()


def test_niente_codice_inline_ne_sigle(crea_nota, capo, segreteria, entra, porta):
    """CSP e linguaggio: né stili o codice inline, né sigle interne."""
    nota = porta(crea_nota(capo), capo, "IN_VERIFICA")
    client = entra(segreteria)
    for indirizzo in (url("dettaglio", nota.pk), url("elenco"), url("lavoro"), url("chiusura")):
        testo = client.get(indirizzo).content.decode()
        corpo = testo[testo.index("<h1") :]
        for vietato in ("style=", "onclick=", "<style", " IRO", " RR", "CDC", "{#", "D-1"):
            assert vietato not in corpo, (indirizzo, vietato)


def test_con_il_percorso_di_navigazione_resta_esci(segreteria, entra):
    pagina = entra(segreteria).get(url("lavoro")).content.decode()
    assert "breadcrumb" in pagina and reverse("account_logout") in pagina
