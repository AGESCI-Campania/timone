"""Pagine dell'anagrafica: accesso per ruolo e percorsi della segreteria."""

import datetime

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from timone.accounts.models import User
from timone.anagrafica import doppioni, importazione, incarichi
from timone.anagrafica.models import (
    BeneficiarioEsterno,
    Capo,
    ImportAnagrafica,
    Incarico,
    TipoIncarico,
    visibili,
)
from timone.core.anno import anno_scout, fine
from timone.core.menu import menu
from timone.core.storico import di

from .csv_finto import adulto, csv, ragazzo

ANNO = str(anno_scout())
ALTRI_RUOLI = [(), ("IRO",), ("RR",), ("REDAZIONE_NEWSLETTER",)]
SENZA_ARGOMENTI = [
    "anagrafica:panoramica",
    "anagrafica:capi",
    "anagrafica:import_elenco",
    "anagrafica:doppioni",
    "anagrafica:incarichi",
    "anagrafica:tipi",
    "anagrafica:tipo_nuovo",
    "anagrafica:esterni",
    "anagrafica:esterno_nuovo",
    "organizzazione:zone",
    "organizzazione:gruppi",
]


@pytest.fixture(autouse=True)
def tipi(db):
    incarichi.carica_tipi_iniziali()


@pytest.fixture
def pagine(crea_capo):
    """Tutte le pagine, anche quelle con un oggetto."""
    persona, altra = (crea_capo(codice_fiscale="AAAAAA80C45F839X") for _ in range(2))
    doppioni.cerca_doppioni()
    tipo = TipoIncarico.objects.get(codice="PATTUGLIA")
    incarico = incarichi.assegna(tipo, persona, datetime.date.today(), None, None)
    esterno = BeneficiarioEsterno.objects.create(nome="Ada", cognome="Neri")
    gruppo = persona.censimento.gruppo
    file = importazione.carica(csv(adulto(1, ANNO_SCOUT=ANNO), ragazzo(2)), None)
    doppione = doppioni.da_controllare().get()
    return [reverse(n) for n in SENZA_ARGOMENTI] + [
        reverse("anagrafica:capo", args=[persona.pk]),
        reverse("anagrafica:import", args=[file.pk]),
        reverse("anagrafica:doppione", args=[doppione.pk]),
        reverse("anagrafica:incarico", args=[incarico.pk]),
        reverse("anagrafica:incarico_assegna", args=[tipo.pk]) + "?q=nome",
        reverse("anagrafica:incarico_assegna", args=[tipo.pk]) + f"?capo={altra.pk}",
        reverse("anagrafica:tipo", args=[tipo.pk]),
        reverse("anagrafica:esterno", args=[esterno.pk]),
        reverse("organizzazione:zona", args=[gruppo.zona_id]),
        reverse("organizzazione:gruppo", args=[gruppo.pk]),
    ]


@pytest.mark.parametrize("ruolo", ["SEGRETERIA", "ADMIN"])
def test_segreteria_e_amministratore_vedono_tutto(pagine, crea_utente, entra, ruolo):
    client = entra(crea_utente(ruolo))
    for url in pagine:
        risposta = client.get(url)
        assert risposta.status_code == 200, url
        html = risposta.content.decode()
        for vietato in (" style=", "<style", "onclick=", "{#", "{%", "Segretino"):
            assert vietato not in html, (url, vietato)


@pytest.mark.parametrize("ruoli", ALTRI_RUOLI)
def test_gli_altri_non_vedono_niente(pagine, crea_utente, crea_capo, entra, ruoli):
    utente = crea_utente(*ruoli)
    client = entra(utente)
    for url in pagine:
        assert client.get(url).status_code == 403, url
        assert client.post(url).status_code == 403, url
    assert not visibili(utente).exists()


AZIONI = [
    ("anagrafica:segnala_doppione", 1),
    ("anagrafica:import_conferma", 1),
    ("anagrafica:import_annulla", 1),
    ("anagrafica:doppione_decidi", 1),
    ("organizzazione:aggiungi_nome", 1),
    ("organizzazione:togli_nome", 1),
    ("organizzazione:unisci", 1),
]


@pytest.mark.parametrize(("nome", "pk"), AZIONI)
def test_azioni_solo_post_e_solo_segreteria(crea_utente, entra, nome, pk):
    url = reverse(nome, args=[pk])
    client = entra(crea_utente("IRO"))
    assert client.post(url).status_code == 403
    assert client.get(url).status_code == 405


def test_senza_accesso_si_va_al_login(client, pagine):
    for url in pagine:
        assert client.get(url).status_code == 302, url


def test_menu(crea_utente, rf):
    def sezioni(utente):
        richiesta = rf.get("/")
        richiesta.user = utente
        return {
            s.etichetta: [v.etichetta for v in voci] for s, voci in menu(richiesta)["menu_sezioni"]
        }

    assert "Import da BuonaStrada" in sezioni(crea_utente("SEGRETERIA"))["Anagrafica"]
    assert "Anagrafica" not in sezioni(crea_utente("IRO"))


def test_elenco_con_ricerca_e_filtri(crea_utente, crea_capo, entra):
    client = entra(crea_utente("SEGRETERIA"))
    anna = crea_capo(nome="Anna", cognome="Verdi")
    ex = crea_capo(nome="Anna", cognome="Neri", attivo=False)
    nascosto = crea_capo(nome="Anna", cognome="Unita", attivo=False)
    Capo.objects.filter(pk=nascosto.pk).update(unito_a=anna)

    def trovati(**filtri):
        return [c.pk for c in client.get(reverse("anagrafica:capi"), filtri).context["pagina"]]

    assert trovati(q="anna") == [anna.pk]
    assert trovati(q="anna", stato="tutti") == [ex.pk, anna.pk]
    assert trovati(q="anna", stato="non-attivi") == [ex.pk]
    assert trovati(q=anna.codice_socio) == [anna.pk]
    zona = anna.censimento.gruppo.zona_id
    assert trovati(q="anna", zona=zona) == [anna.pk]
    assert trovati(q="anna", zona=zona + 999) == trovati(q="anna", zona="regionale") == []


def test_scheda_con_consensi(crea_utente, crea_capo, entra):
    capo = crea_capo(codice_fiscale="AAAAAA80C45F839X")
    html = entra(crea_utente("SEGRETERIA")).get(reverse("anagrafica:capo", args=[capo.pk]))
    for testo in ("AAAAAA80C45F839X", "Comunicazioni commerciali (2C)", "PROVA 1", capo.email):
        assert testo in html.content.decode()


def test_percorso_dell_import(crea_utente, entra, django_capture_on_commit_callbacks):
    client = entra(crea_utente("SEGRETERIA"))
    elenco = reverse("anagrafica:import_elenco")

    def carica(contenuto):
        return client.post(elenco, {"file": SimpleUploadedFile("soci.csv", contenuto)})

    assert "Mancano le colonne" in carica(b"sep=,\r\nA,B\r\n").content.decode()
    assert not ImportAnagrafica.objects.exists()

    risposta = carica(csv(adulto(1, ANNO_SCOUT=ANNO), ragazzo(2)))
    fatto = ImportAnagrafica.objects.get()
    pagina = reverse("anagrafica:import", args=[fatto.pk])
    assert risposta.url == pagina
    anteprima = client.get(pagina)
    html = anteprima.content.decode()
    assert "CognomeAAAB" in html and "ZONA HIRPINIA" in html and "Minorenni" not in html

    conferma = reverse("anagrafica:import_conferma", args=[fatto.pk])
    vecchia = client.post(conferma, {"impronta": "altra"}, follow=True)
    assert "non è stato importato niente" in vecchia.content.decode()
    assert not Capo.objects.filter(cognome="CognomeAAAB").exists()
    with django_capture_on_commit_callbacks(execute=True):
        client.post(conferma, {"impronta": anteprima.context["piano"].impronta})
    assert Capo.objects.filter(cognome="CognomeAAAB", attivo=True).exists()
    assert "Capi nuovi" in client.get(pagina).content.decode()


def test_annullare_l_import(crea_utente, entra):
    client = entra(crea_utente("SEGRETERIA"))
    fatto = importazione.carica(csv(adulto(1, ANNO_SCOUT=ANNO)), None)
    client.post(reverse("anagrafica:import_annulla", args=[fatto.pk]))
    fatto.refresh_from_db()
    assert fatto.stato == "ANNULLATO" and not Capo.objects.filter(cognome="CognomeAAAB").exists()


def test_file_troppo_grande(crea_utente, entra, monkeypatch):
    monkeypatch.setattr("timone.anagrafica.forms.DIMENSIONE_MASSIMA", 10)
    file = SimpleUploadedFile("soci.csv", csv(adulto(1, ANNO_SCOUT=ANNO)))
    risposta = entra(crea_utente("SEGRETERIA")).post(
        reverse("anagrafica:import_elenco"), {"file": file}
    )
    assert "troppo grande" in risposta.content.decode()


def test_doppione_dalla_pagina(crea_utente, crea_capo, entra):
    client = entra(crea_utente("SEGRETERIA"))
    uno, due = crea_capo(), crea_capo()
    url = reverse("anagrafica:segnala_doppione", args=[uno.pk])
    pagina = client.post(url, {"codice": due.codice_socio}).url
    decidi = pagina + "decidi/"
    assert (
        "indica quale vale"
        in client.post(decidi, {"decisione": "collega"}, follow=True).content.decode()
    )
    client.post(decidi, {"decisione": "collega", "vale": due.codice_valido_id})
    uno.refresh_from_db()
    assert uno.unito_a == due
    assert client.get(reverse("anagrafica:capo", args=[uno.pk])).status_code == 404
    assert "Annulla il collegamento" in client.get(pagina).content.decode()
    client.post(decidi, {"decisione": "annulla"})
    uno.refresh_from_db()
    assert uno.unito_a is None
    client.post(decidi, {"decisione": "diverse"})
    assert not doppioni.da_controllare().exists()


def test_incarico_dalle_pagine(crea_utente, crea_capo, entra):
    client = entra(crea_utente("SEGRETERIA"))
    iro = TipoIncarico.objects.get(codice=TipoIncarico.IRO)
    lei, altra = crea_capo(sesso="F", nome="Zoe"), crea_capo(sesso="F", nome="Zoe")
    lui = crea_capo(sesso="M", nome="Zoe")
    url = reverse("anagrafica:incarico_assegna", args=[iro.pk])
    assert set(client.get(url, {"q": "zoe", "sesso": "F"}).context["trovati"]) == {lei, altra}
    assert lui in client.get(url, {"q": "zoe"}).context["trovati"]

    oggi = datetime.date.today()
    form = client.get(url, {"capo": lei.pk}).context["form"]
    assert form["al"].value() == fine(anno_scout())
    date = {"dal": oggi.isoformat(), "al": ""}
    assert client.post(f"{url}?capo={lei.pk}", date).status_code == 302
    assert (
        "posto femminile è occupato" in client.post(f"{url}?capo={altra.pk}", date).content.decode()
    )
    incarico = Incarico.objects.get()
    client.post(reverse("anagrafica:incarico", args=[incarico.pk]), {"al": oggi.isoformat()})
    incarico.refresh_from_db()
    assert incarico.al == oggi
    risposta = client.post(reverse("anagrafica:incarico", args=[incarico.pk]), {"elimina": "1"})
    assert "già iniziato" in risposta.content.decode()


def test_tipo_nuovo_non_prende_mai_un_codice_che_da_un_ruolo(crea_utente, entra):
    client = entra(crea_utente("SEGRETERIA"))
    TipoIncarico.objects.all().delete()
    dati = {"nome": "IRO", "posti": "SINGOLO", "ordine": "5", "attivo": "on"}
    client.post(reverse("anagrafica:tipo_nuovo"), dati)
    nuovo = TipoIncarico.objects.get()
    assert nuovo.codice.startswith("tipo-") and not nuovo.di_sistema
    client.post(reverse("anagrafica:tipo", args=[nuovo.pk]), {**dati, "nome": "Altro"})
    codice = nuovo.codice
    nuovo.refresh_from_db()
    assert (nuovo.nome, nuovo.codice) == ("Altro", codice)


def test_tipo_di_sistema_dalla_pagina(crea_utente, entra):
    client = entra(crea_utente("SEGRETERIA"))
    iro = TipoIncarico.objects.get(codice="IRO")
    client.post(
        reverse("anagrafica:tipo", args=[iro.pk]),
        {"nome": "Organizzazione", "ordine": "1", "posti": "LIBERO"},
    )
    iro.refresh_from_db()
    assert (iro.nome, iro.posti, iro.attivo) == ("Organizzazione", "DIARCHIA", True)


def test_beneficiari_esterni(crea_utente, entra):
    client = entra(crea_utente("SEGRETERIA"))
    dati = {
        "nome": "Ada",
        "cognome": "Neri",
        "codice_fiscale": "aaaaaa80c45f839x",
        "email": "ada@example.org",
        "attivo": "on",
    }
    utenti = User.objects.count()
    client.post(reverse("anagrafica:esterno_nuovo"), dati)
    ada = BeneficiarioEsterno.objects.get()
    assert ada.codice_fiscale == "AAAAAA80C45F839X" and User.objects.count() == utenti
    assert (
        "già registrato" in client.post(reverse("anagrafica:esterno_nuovo"), dati).content.decode()
    )
    dati |= {"codice_fiscale": ada.codice_fiscale, "email": "x@example.org"}
    client.post(reverse("anagrafica:esterno", args=[ada.pk]), dati)
    voce = di(ada).first()
    assert voce.dettagli == {"campi": ["email"]} and "x@example.org" not in voce.descrizione
    assert list(client.get(reverse("anagrafica:esterni"), {"q": "ner"}).context["pagina"]) == [ada]
