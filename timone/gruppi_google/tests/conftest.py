"""Google finto e liste inventate: nessuna prova chiama Google davvero."""

import datetime
import io

import pytest
from django.utils import timezone
from openpyxl import Workbook

from timone.core.anno import anno_scout
from timone.eventi.models import Evento
from timone.gruppi_google import aggiornamento, client, services, temporanee
from timone.gruppi_google.models import MailingList
from timone.gruppi_google.ragazzi_xlsx import COLONNE
from timone.pubblici.criteri import CORRENTE
from timone.pubblici.models import Pubblico, SocioGiovane

from .google_in_memoria import GoogleInMemoria

CASELLA = "segreteria@example.org"


@pytest.fixture(autouse=True)
def dominio(configura):
    configura(gruppi_dominio="example.org")


@pytest.fixture
def google(configura, monkeypatch):
    configura(gruppi_chiave="{}", gruppi_proprietario=CASELLA)
    finto = GoogleInMemoria()
    monkeypatch.setattr(client, "ClientGruppi", finto)
    return finto


@pytest.fixture
def segretaria(crea_utente):
    return crea_utente("SEGRETERIA")


@pytest.fixture
def capi(crea_capo):
    return [crea_capo() for _ in range(6)]


@pytest.fixture
def tutti(db):
    return Pubblico.objects.create(nome="Capi censiti", criteri={"blocchi": [{"anno": [CORRENTE]}]})


@pytest.fixture
def lista(tutti, segretaria):
    return services.crea(
        MailingList(nome="Capi", indirizzo="capi-tutti@example.org", pubblico=tutti),
        utente=segretaria,
    )


@pytest.fixture
def accendi(segretaria, google):
    """accendi(lista) -> anteprima, conferma e primo aggiornamento."""

    def fai(lista, **opzioni):
        vista = services.anteprima(lista, utente=segretaria)
        services.accendi(lista, vista.firma, utente=segretaria, **opzioni)
        aggiornamento.aggiorna_liste()
        lista.refresh_from_db()
        return lista

    return fai


@pytest.fixture
def aggiorna(segretaria):
    def fai(lista):
        lista.refresh_from_db()
        services.aggiorna_adesso(lista, utente=segretaria)
        aggiornamento.aggiorna_liste()
        lista.refresh_from_db()
        return lista

    return fai


@pytest.fixture
def crea_giovane(crea_capo):
    gruppo = crea_capo(attivo=False).codice_valido.censimenti.get().gruppo

    def crea(n, **campi):
        oggi = timezone.localdate()
        dati = {
            "nome": f"Rover{n}",
            "cognome": "Prova",
            "sesso": "M",
            "email": f"rs{n}@example.com",
            "data_nascita": oggi - datetime.timedelta(days=365 * 18),
            "anno_scout": anno_scout(),
            "ultimo_import_il": timezone.now(),
            "gruppo": gruppo,
        }
        return SocioGiovane.objects.create(codice_socio=str(8_000_000 + n), **{**dati, **campi})

    return crea


def riga(n, **campi):
    dati = {
        "email": f"eg{n}@example.com",
        "codice_socio": 7_000_000 + n,
        "nome": f"Guida{n}",
        "cognome": "Inventata",
        "sesso": "f",
        "reparto": "Reparto Prova",
        "gruppo": "PROVA 1",
        "zona": "ZONA PROVA",
        "squadriglia": "Volpi",
    }
    return {**dati, **campi}


def xlsx(*righe, colonne=tuple(COLONNE)):
    cartella = Workbook()
    foglio = cartella.active
    foglio.append(list(colonne))
    for dati in righe:
        foglio.append([dati.get(COLONNE.get(c, ""), "") for c in colonne])
    uscita = io.BytesIO()
    cartella.save(uscita)
    return uscita.getvalue()


@pytest.fixture
def temporanea(segretaria):
    """Una lista E/G con tre Guide già confermate."""
    lista = services.crea(
        MailingList(
            nome="Campetti",
            indirizzo="eg-campetti@example.org",
            evento=Evento.objects.create(titolo="Campetti di prova"),
            data_chiusura=timezone.localdate() + datetime.timedelta(days=10),
        ),
        utente=segretaria,
    )
    caricato = temporanee.carica(lista, xlsx(*(riga(n) for n in range(3))), utente=segretaria)
    temporanee.conferma(caricato, utente=segretaria)
    return lista
