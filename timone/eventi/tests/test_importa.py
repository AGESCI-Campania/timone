"""Import degli eventi da xlsx, con file creati nel test."""

import datetime
import io

import pytest
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone
from openpyxl import Workbook, load_workbook

from timone.accounts.models import User
from timone.eventi import importa
from timone.eventi.models import Evento, ImportEventi

P, C = datetime.date(2027, 6, 1), datetime.date(2027, 9, 1)


def xlsx(*righe, colonne=None):
    libro = Workbook()
    libro.active.append(colonne or list(importa.COLONNE.values()))
    for riga in righe:
        libro.active.append(riga)
    uscita = io.BytesIO()
    libro.save(uscita)
    uscita.seek(0)
    return uscita


@pytest.fixture
def riga(crea_capo):
    def fai(titolo="Campo", codice=None, link=None, uno=None, due=None, p=P, c=C, email=None):
        uno = uno or crea_capo()
        secondo = (int(due.codice_socio), due.email) if due else (None, None)
        return [titolo, codice, link, int(uno.codice_socio), email or uno.email, *secondo, p, c]

    return fai


@pytest.fixture
def segreteria(crea_utente):
    return crea_utente("SEGRETERIA")


def anomalie(file):
    return " ".join(a for v in importa.analizza(importa.leggi(file)) for a in v.anomalie)


@pytest.fixture
def carica(entra, segreteria):
    client = entra(segreteria)

    def fai(file, conferma=True):
        dati = {"file": SimpleUploadedFile("eventi.xlsx", file.getvalue())}
        risposta = client.post(reverse("eventi:carica"), dati)
        if risposta.status_code != 302:
            return risposta
        pagina = client.get(risposta.url)
        if conferma:
            impronta = pagina.context["impronta"]
            return client.post(risposta.url, {"conferma": "1", "impronta": impronta}, follow=True)
        return pagina

    return fai


def test_modello_scaricabile_si_rilegge():
    contenuto = importa.modello()
    foglio = load_workbook(io.BytesIO(contenuto)).worksheets[0]
    assert [c.value for c in foglio[1]] == list(importa.COLONNE.values())
    with pytest.raises(importa.FileNonValido, match="non contiene eventi"):
        importa.leggi(io.BytesIO(contenuto))


def test_import_e_ripetizione(carica, riga, crea_capo):
    uno, due = crea_capo(), crea_capo()
    file = xlsx(riga("Campo A", 101, uno=uno, due=due), riga("Campo B"))
    carica(file)
    assert Evento.objects.count() == 2
    evento = Evento.objects.get(codice_buonacaccia="101")
    assert (evento.scadenza_preventivo, evento.scadenza_consuntivo) == (P, C)
    assert {c.capo for c in evento.capicampo.attivi()} == {uno, due}
    assert User.objects.filter(capo__in=(uno, due)).count() == 2
    assert ImportEventi.objects.get().riepilogo == {"nuovi": 2, "aggiornati": 0}
    # Ripetuto: quello con il codice si aggiorna senza effetti, e l'account non cambia
    carica(xlsx(riga("Campo A bis", None, "https://buonacaccia.net/EVENT.aspx?e=101", uno, due)))
    evento.refresh_from_db()
    assert evento.titolo == "Campo A bis" and Evento.objects.count() == 2
    assert evento.capicampo.count() == 2


def test_aggiornamento_dei_capicampo(carica, riga, crea_capo):
    uno, due, tre = crea_capo(), crea_capo(), crea_capo()
    carica(xlsx(riga(codice=7, uno=uno, due=due)))
    evento = Evento.objects.get()
    # Il capocampo 2 vuoto non toglie nessuno
    pagina = carica(xlsx(riga(codice=7, uno=uno)), conferma=False)
    assert "resta capocampo" in pagina.text
    carica(xlsx(riga(codice=7, uno=uno)))
    assert evento.capicampo.attivi().count() == 2
    assert "indica anche il secondo" in anomalie(xlsx(riga(codice=7, uno=tre)))
    carica(xlsx(riga(codice=7, uno=uno, due=tre)))
    assert {c.capo for c in evento.capicampo.attivi()} == {uno, tre}


@pytest.mark.parametrize(
    ("campi", "atteso"),
    [
        ({"titolo": None}, "Manca: Titolo"),
        ({"p": C, "c": P}, "successiva"),
        ({"p": "domani"}, "la data va scritta"),
        ({"c": None}, "Manca: Scadenza consuntivo"),
        ({"codice": 5, "link": "https://buonacaccia.net/event.aspx?e=6"}, "due eventi diversi"),
        ({"codice": "abc"}, "sole cifre"),
        ({"email": "storta"}, "Email non valida"),
    ],
)
def test_anomalie_della_riga(riga, campi, atteso):
    assert atteso in anomalie(xlsx(riga(**campi)))


def test_anomalie_sulle_persone(riga, crea_capo, crea_utente):
    ignoto = riga()
    ignoto[3] = 1
    assert "non presente in anagrafica" in anomalie(xlsx(ignoto))
    senza_email = riga(due=crea_capo())
    senza_email[6] = None
    assert "Manca: Email capocampo 2" in anomalie(xlsx(senza_email))
    uno = crea_capo()
    assert "stessa persona" in anomalie(xlsx(riga(uno=uno, due=uno)))
    altro = crea_utente()
    assert "un'altra persona" in anomalie(xlsx(riga(email=altro.email.upper())))
    # Chi ha già un account lo tiene: l'email del file non conta
    assert anomalie(xlsx(riga(uno=altro.capo, email="nuova@example.org"))) == ""
    assert "persone diverse" in anomalie(
        xlsx(riga(email="x@example.org"), riga("Due", email="X@example.org"))
    )
    assert "email diverse" in anomalie(
        xlsx(riga(uno=uno, email="a@example.org"), riga("Due", uno=uno, email="b@example.org"))
    )
    assert "più volte nel file" in anomalie(xlsx(riga(codice=3), riga(codice=3)))


def test_un_anomalia_blocca_tutto(carica, riga):
    risposta = carica(xlsx(riga("Buono"), riga("Storto", codice="abc")))
    assert "nessun evento è stato importato" in risposta.text
    assert not Evento.objects.exists() and not User.objects.filter(email__startswith="capo")


def test_titolo_presente_avviso(carica, riga):
    carica(xlsx(riga("Campo")))
    pagina = carica(xlsx(riga("campo")), conferma=False)
    assert "Esiste già un evento con questo titolo" in pagina.text


def test_conferma_vale_solo_per_quanto_visto(entra, segreteria, riga, carica, crea_capo):
    capo = crea_capo()
    pagina = carica(xlsx(riga(uno=capo)), conferma=False)
    vista, indirizzo = pagina.context["impronta"], pagina.wsgi_request.path
    User.objects.create_user("intanto@example.org", capo=capo)
    client = entra(segreteria)
    risposta = client.post(indirizzo, {"conferma": "1", "impronta": vista}, follow=True)
    assert "sono cambiati" in risposta.text and not Evento.objects.exists()
    client.post(indirizzo, {"annulla": "1"})
    assert client.get(indirizzo).status_code == 404


def test_file_non_validi(carica, riga):
    assert "leggibile" in carica(io.BytesIO(b"PK non un xlsx")).text
    assert "mancano le colonne" in carica(xlsx(["x"], colonne=["Titolo evento"])).text
    ignota = xlsx([*riga(), "x"], colonne=[*importa.COLONNE.values(), "Altro"])
    assert "colonne sconosciute" in carica(ignota).text
    assert not ImportEventi.objects.exists()


def test_il_file_dura_30_giorni(db, segreteria, django_capture_on_commit_callbacks):
    def crea(giorni, stato):
        caricato = ImportEventi.objects.create(
            caricato_da=segreteria, file=ContentFile(b"x", name="eventi.xlsx"), stato=stato
        )
        quando = timezone.now() - datetime.timedelta(days=giorni)
        ImportEventi.objects.filter(pk=caricato.pk).update(caricato_il=quando)
        return caricato

    fatto, lasciato, recente = (
        crea(31, "CONFERMATO"),
        crea(31, "ANTEPRIMA"),
        crea(29, "ANTEPRIMA"),
    )
    archivio, nome = fatto.file.storage, fatto.file.name
    with django_capture_on_commit_callbacks(execute=True):
        assert importa.elimina_file_scaduti() == 2
    for caricato in (fatto, lasciato, recente):
        caricato.refresh_from_db()
    assert not archivio.exists(nome) and not fatto.file and fatto.stato == "CONFERMATO"
    assert lasciato.stato == "ANNULLATO"
    assert recente.file and recente.stato == "ANTEPRIMA"
