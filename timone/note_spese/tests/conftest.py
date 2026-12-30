"""Dati inventati per i test delle note spese."""

import datetime
import io
from decimal import Decimal

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from PIL import Image
from pypdf import PdfWriter

from timone.anagrafica.models import Incarico, TipoIncarico
from timone.centri.models import CentroDiCosto
from timone.core.anno import anno_scout
from timone.eventi.models import Evento
from timone.note_spese import anticipi, caricamento, compilazione, openrouteservice, transizioni
from timone.note_spese.models import CategoriaSpesa, Localita, TariffaChilometrica

IBAN = "IT60X0542811101000000123456"  # esempio pubblico, non è un conto vero
ALTRO_IBAN = "DE89370400440532013000"


@pytest.fixture(autouse=True)
def dati_iniziali(db, settings):
    """Categorie e tariffe; le tariffe valgono da prima, per non dipendere dal giorno dei test."""
    settings.TIMONE_CHIAVE_CIFRATURA = "prova"
    caricamento.categorie()
    caricamento.tariffe()
    TariffaChilometrica.objects.update(dal=datetime.date(2020, 1, 1))


@pytest.fixture(autouse=True)
def km(monkeypatch):
    """Distanze simulate: km["Napoli"] = 100 vale per ogni tratta che parte da lì. None = guasto."""
    distanze: dict[str, object] = {}

    def distanza(partenza, arrivo):
        valore = distanze.get(partenza.nome, 100)
        if valore is None:
            raise openrouteservice.ServizioNonDisponibile("spento")
        return Decimal(str(valore))

    monkeypatch.setattr(openrouteservice, "distanza_km", distanza)
    return distanze


@pytest.fixture
def centro(db):
    return CentroDiCosto.objects.create(codice="C1", nome="Centro uno")


@pytest.fixture
def evento(db):
    oggi = timezone.localdate()
    return Evento.objects.create(titolo="Campo di prova", dal=oggi, al=oggi)


@pytest.fixture
def localita(db):
    def crea(nome: str) -> Localita:
        return Localita.objects.get_or_create(
            nome=nome,
            defaults={
                "nome_ricerca": nome.lower(),
                "sigla": "NA",
                "latitudine": "40.8",
                "longitudine": "14.2",
            },
        )[0]

    return crea


def pdf_vuoto(pagine: int = 1) -> bytes:
    scrittore = PdfWriter()
    for _ in range(pagine):
        scrittore.add_blank_page(200, 200)
    uscita = io.BytesIO()
    scrittore.write(uscita)
    return uscita.getvalue()


def immagine(formato: str = "JPEG", lati: tuple[int, int] = (60, 40), modo: str = "RGB") -> bytes:
    uscita = io.BytesIO()
    Image.new(modo, lati).save(uscita, format=formato)
    return uscita.getvalue()


def file(contenuto: bytes | None = None, nome: str = "scontrino.pdf") -> SimpleUploadedFile:
    return SimpleUploadedFile(nome, pdf_vuoto() if contenuto is None else contenuto)


def categoria(codice: str) -> CategoriaSpesa:
    return CategoriaSpesa.objects.get(codice=codice)


@pytest.fixture
def capo(crea_utente):
    """Un capo con il proprio account."""
    return crea_utente()


@pytest.fixture
def segreteria(crea_utente):
    return crea_utente("SEGRETERIA")


@pytest.fixture
def nomina(crea_utente):
    """nomina("IRO", "F") -> utente con l'incarico in anagrafica e il ruolo corrispondente."""

    def crea(codice: str, sesso: str):
        utente = crea_utente(codice)
        utente.capo.sesso = sesso
        utente.capo.save()
        tipo, _ = TipoIncarico.objects.get_or_create(
            codice=codice, defaults={"nome": f"Incarico {codice}"}
        )
        Incarico.objects.create(
            tipo=tipo, capo=utente.capo, dal=timezone.localdate() - datetime.timedelta(days=5)
        )
        return utente

    return crea


@pytest.fixture
def crea_nota(evento, centro):
    """crea_nota(utente) -> bozza pronta da inviare: IBAN e una spesa da 40 € con giustificativo."""

    def crea(utente, *, importo: int | None = 40_00, giorno=None, **campi):
        nota = compilazione.crea_nota(
            utente, evento=campi.pop("evento", evento), incarico="Staff", centro=centro, **campi
        )
        nota = compilazione.imposta_iban(nota, utente, IBAN, nota.beneficiario)
        if importo is not None:
            riga = compilazione.salva_spesa(
                nota,
                utente,
                categoria=categoria("parcheggio"),
                data=giorno or timezone.localdate(),
                importo=importo,
            )
            compilazione.carica(nota, utente, file(), [riga])
        return nota

    return crea


@pytest.fixture
def viaggio(localita):
    """viaggio(nota, utente, "Napoli", "Roma", passeggeri=[...]) -> riga auto."""

    def crea(nota, utente, da: str, a: str, *, voce="auto-andata-ritorno", **campi):
        dati = {"data": timezone.localdate(), "targa": "AA000AA", **campi}
        return compilazione.salva_viaggio(
            nota,
            utente,
            categoria=categoria(voce),
            partenza=localita(da),
            arrivo=localita(a),
            **dati,
        )

    return crea


@pytest.fixture
def porta(segreteria):
    """porta(nota, titolare, "APPROVATA") -> la nota in quello stato, passando dai servizi."""

    def fai(nota, titolare, stato: str, firma=None):
        nota = transizioni.invia(nota, titolare, dichiarazione=True)
        if stato == "INVIATA":
            return nota
        nota = transizioni.prendi_in_carico(nota, segreteria)
        if stato == "IN_VERIFICA":
            return nota
        nota = transizioni.approva(nota, segreteria)
        if stato == "APPROVATA":
            return nota
        nota = transizioni.autorizza(nota, firma)
        if stato == "AUTORIZZATA":
            return nota
        return transizioni.liquida(
            nota, segreteria, data=timezone.localdate(), riferimento="CRO 123"
        )

    return fai


@pytest.fixture
def crea_anticipo(evento, centro, segreteria):
    """crea_anticipo(utente, "EROGATO", firma=iro) -> anticipo da 100 € in quello stato."""

    def fai(utente, stato: str = "RICHIESTO", *, firma=None, importo=100_00, **campi):
        dati = {"evento": evento, "centro": centro, "scopo": "Caparra", **campi}
        dati.setdefault("valore_iban", IBAN)
        a = anticipi.richiedi(utente, importo=importo, **dati)
        if stato == "RICHIESTO":
            return a
        a = anticipi.prendi_in_carico(a, segreteria)
        if stato == "IN_VERIFICA":
            return a
        a = anticipi.approva(a, segreteria)
        if stato == "APPROVATO":
            return a
        a = anticipi.autorizza(a, firma)
        if stato == "AUTORIZZATO":
            return a
        return anticipi.eroga(a, segreteria, data=timezone.localdate(), riferimento="CRO A")

    return fai


@pytest.fixture
def anno_corrente():
    return anno_scout()


@pytest.fixture
def e_il(monkeypatch):
    """e_il(2027, 9, 20): da qui in poi è quel giorno, alle 10."""

    def fai(anno: int, mese: int, giorno: int):
        adesso = datetime.datetime(anno, mese, giorno, 10, tzinfo=datetime.UTC)
        monkeypatch.setattr(timezone, "now", lambda: adesso)

    return fai
