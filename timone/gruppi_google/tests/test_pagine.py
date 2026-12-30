"""Pagine delle mailing list: chi le vede, che cosa mostrano, i moduli."""

import datetime
import io
import re

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook

from timone.eventi.models import Evento
from timone.gruppi_google import aggiornamento
from timone.gruppi_google.models import MailingList
from timone.pubblici.models import Pubblico

from .conftest import riga, xlsx

pytestmark = pytest.mark.django_db


def url(nome, *args):
    return reverse(f"gruppi_google:{nome}", args=args)


def html(risposta):
    assert risposta.status_code == 200
    pagina = risposta.content.decode()
    # CSP: nessuno stile o codice inline nei modelli di questa app
    assert not re.search(r"\sstyle=|\son\w+=|<style", pagina)
    return pagina


@pytest.mark.parametrize(
    ("ruoli", "elenco", "resto"),
    [
        (("SEGRETERIA",), 200, 200),
        (("ADMIN",), 200, 200),
        (("REDAZIONE_NEWSLETTER",), 200, 403),
        (("IRO",), 403, 403),
        (("RR",), 403, 403),
        ((), 403, 403),
    ],
)
def test_pagine_per_ruolo(lista, temporanea, crea_utente, entra, google, ruoli, elenco, resto):
    client = entra(crea_utente(*ruoli))
    assert client.get(url("elenco")).status_code == elenco
    pagine = [url(n) for n in ("nuova", "collega", "temporanea", "modello")]
    for pk in (lista.pk, temporanea.pk):
        pagine += [url(n, pk) for n in ("lista", "membri", "modifica", "anteprima")]
    for pagina in pagine:
        assert client.get(pagina).status_code == resto, pagina
    if resto == 403:
        for nome in ("spegni", "aggiorna", "rimuovi", "escludi", "riammetti", "chiusura"):
            assert client.post(url(nome, temporanea.pk)).status_code == 403
        assert client.post(url("carica_file", temporanea.pk)).status_code == 403
        assert client.post(url("collegamento")).status_code == 403
    assert MailingList.objects.count() == 2


def test_senza_accesso_si_va_al_login(client):
    assert "/accounts/login/" in client.get(url("elenco")).url


def test_la_redazione_vede_solo_nomi_e_numeri(lista, temporanea, capi, crea_utente, entra, accendi):
    accendi(lista)
    accendi(temporanea)
    pagina = html(entra(crea_utente("REDAZIONE_NEWSLETTER")).get(url("elenco")))
    assert "Campetti" in pagina and "meno di 5" in pagina and "<td>7</td>" in pagina
    for vietato in ("capi-tutti@", "eg-campetti@", "Guida1", capi[0].email):
        assert vietato not in pagina


def test_menu(crea_utente, entra, lista):
    assert "Mailing list" in html(entra(crea_utente("SEGRETERIA")).get(url("elenco")))


def test_pagina_dei_membri(temporanea, segretaria, entra):
    client = entra(segretaria)
    risposta = client.get(url("membri", temporanea.pk))
    pagina = html(risposta)
    assert "no-store" in risposta["Cache-Control"]
    for atteso in ("Guida1", "eg1@example.com", "7000001", "Volpi", "Da aggiungere"):
        assert atteso in pagina
    ragazzo = temporanea.ragazzi.get(codice_socio="7000001")
    client.post(url("escludi", temporanea.pk), {"tipo": "ragazzo", "persona": ragazzo.pk})
    assert "Guida1" not in html(client.get(url("membri", temporanea.pk)))
    escluso = temporanea.esclusi.get()
    assert "Guida1" in html(client.get(url("lista", temporanea.pk)))
    client.post(url("riammetti", temporanea.pk), {"escluso": escluso.pk})
    assert "Guida1" in html(client.get(url("membri", temporanea.pk)))


def test_creare_accendere_e_spegnere(tutti, capi, segretaria, entra, google):
    client = entra(segretaria)
    dati = {"nome": "Zona", "pubblico": tutti.pk, "indirizzo": "Zona-Prova", "profilo": "AVVISI"}
    assert "cominciare" in html(client.post(url("nuova"), {**dati, "indirizzo": "pippo-x"}))
    client.post(url("nuova"), dati)
    lista = MailingList.objects.get()
    assert lista.indirizzo == "zona-prova@example.org" and lista.creata_da == segretaria
    pagina = html(client.get(url("anteprima", lista.pk)))
    assert capi[0].nome_completo in pagina and google.scritture == []
    firma = re.search(r'name="firma" value="(\w+)"', pagina).group(1)
    client.post(url("anteprima", lista.pk), {"firma": "sbagliata"})
    lista.refresh_from_db()
    assert not lista.accesa
    client.post(url("anteprima", lista.pk), {"firma": firma})
    aggiornamento.aggiorna_liste()
    pagina = html(client.get(url("lista", lista.pk)))
    assert "Accesa" in pagina and "Riuscito" in pagina
    # L'indirizzo non si cambia più, il resto sì
    client.post(url("modifica", lista.pk), {**dati, "nome": "Nuovo nome", "indirizzo": "zona-x"})
    lista.refresh_from_db()
    assert (lista.nome, lista.indirizzo) == ("Nuovo nome", "zona-prova@example.org")
    client.post(url("aggiorna", lista.pk))
    client.post(url("spegni", lista.pk))
    risposta = client.post(url("rimuovi", lista.pk))
    assert risposta.url == url("elenco") and not MailingList.objects.exists()


def test_collegare_un_gruppo(tutti, segretaria, entra, google):
    google.nasce("vecchia.lista@example.org")
    client = entra(segretaria)
    dati = {"nome": "V", "pubblico": tutti.pk, "profilo": "AVVISI"}
    client.post(url("collega"), {**dati, "indirizzo": "vecchia.lista@example.org"})
    lista = MailingList.objects.get()
    assert lista.adottata
    pagina = html(client.get(url("anteprima", lista.pk)))
    assert 'name="cambia_impostazioni"' in pagina and "conversazioni" in pagina


def test_lista_temporanea_dalle_pagine(segretaria, entra):
    client = entra(segretaria)
    evento = Evento.objects.create(titolo="Evento di prova")
    chiusura = timezone.localdate() + datetime.timedelta(days=5)
    dati = {"nome": "EG", "evento": evento.pk, "indirizzo": "eg-prova"}
    assert MailingList.objects.count() == 0
    html(client.post(url("temporanea"), dati))  # la data è obbligatoria
    assert MailingList.objects.count() == 0
    client.post(url("temporanea"), {**dati, "data_chiusura": chiusura.isoformat()})
    lista = MailingList.objects.get()
    html(client.get(url("lista", lista.pk)))

    def carica(contenuto):
        return client.post(
            url("carica_file", lista.pk), {"file": SimpleUploadedFile("x.xlsx", contenuto)}
        )

    assert carica(b"rotto").url == url("lista", lista.pk)
    anteprima = carica(xlsx(riga(1), riga(2, sesso="x"))).url
    pagina = html(client.get(anteprima))
    assert "Guida1" in pagina and "Riga 3" in pagina and not lista.ragazzi.exists()
    client.post(anteprima, {"conferma": "1"})
    assert lista.ragazzi.count() == 1
    assert client.get(anteprima).status_code == 404
    client.post(carica(xlsx(riga(8))).url, {"annulla": "1"})
    assert lista.ragazzi.get().nome == "Guida1"

    nuova = chiusura + datetime.timedelta(days=5)
    client.post(url("chiusura", lista.pk), {"data_chiusura": nuova.isoformat()})
    lista.refresh_from_db()
    assert lista.data_chiusura == nuova
    client.post(url("modifica", lista.pk), {"nome": "EG nuova", "indirizzo": "eg-altra"})
    lista.refresh_from_db()
    assert (lista.nome, lista.indirizzo) == ("EG nuova", "eg-altra@example.org")


def test_modello_scaricabile(segretaria, entra):
    risposta = entra(segretaria).get(url("modello"))
    foglio = load_workbook(io.BytesIO(risposta.content)).worksheets[0]
    assert [c.value for c in foglio[1]][:3] == ["Email", "Codice socio", "Nome"]


def test_controllo_del_collegamento(segretaria, entra, google, settings):
    client = entra(segretaria)
    risposta = client.post(url("collegamento"), follow=True)
    assert "Il collegamento con Google funziona" in html(risposta)
    settings.GRUPPI_SERVICE_ACCOUNT_JSON = ""
    assert "non è collegato" in html(client.post(url("collegamento"), follow=True))


def test_pubblico_di_una_lista_non_lo_cambia_la_redazione(lista, tutti, crea_utente, entra):
    client = entra(crea_utente("REDAZIONE_NEWSLETTER"))
    client.post(
        reverse("pubblici:modifica", args=[tutti.pk]),
        {"nome": "Cambiato", "destinatari": "CAPI", "form-TOTAL_FORMS": 0, "form-INITIAL_FORMS": 0},
    )
    assert Pubblico.objects.get().nome == "Capi censiti"


@pytest.mark.parametrize("nome", ["nuova", "collega", "temporanea"])
def test_la_scelta_con_ricerca_ha_un_segnaposto(nome, segretaria, entra):
    """Senza, il componente del tema va in errore nel browser e non si apre."""
    pagina = entra(segretaria).get(reverse(f"gruppi_google:{nome}")).content.decode()
    assert "data-bs-placeholder=" in pagina and 'data-bs-placeholder=""' not in pagina
