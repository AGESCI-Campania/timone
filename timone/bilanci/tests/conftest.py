"""Eventi con capicampo già entrati in Timone. Tutti i dati sono inventati."""

import datetime

import pytest
from django.utils import timezone

from timone.bilanci import services, transizioni
from timone.eventi.dati import carica_tipi
from timone.eventi.models import Evento, TipoEvento
from timone.eventi.services import Persona, salva_evento

IBAN = "IT60X0542811101000000123456"  # esempio pubblico, non è di nessuno
OGGI = datetime.date.today()


@pytest.fixture(autouse=True)
def chiave(settings):
    settings.TIMONE_CHIAVE_CIFRATURA = "chiave di prova"


@pytest.fixture
def segreteria(crea_utente):
    return crea_utente("SEGRETERIA")


@pytest.fixture
def capocampo(crea_utente):
    def crea():
        utente = crea_utente()
        utente.last_login = timezone.now()
        utente.save()
        return utente

    return crea


@pytest.fixture
def crea_evento(segreteria):
    def crea(*utenti, tipo="ross", **campi) -> Evento:
        carica_tipi()
        dati = {
            "titolo": "Campo di prova",
            "tipo": TipoEvento.objects.get(codice=tipo),
            "dal": OGGI,
            "al": OGGI,
            "localita": "Paese inventato",
            **campi,
        }
        persone = [Persona(u.capo, "") for u in utenti]
        return salva_evento(None, dati, persone, utente=segreteria)

    return crea


@pytest.fixture
def riga():
    def crea(evento, fase, utente, euro=10, causale="B21", conto="C", quantita=1, **campi):
        dati = {
            "descrizione": "Spesa di prova",
            "costo_unitario_cent": round(euro * 100),
            "quantita": quantita,
            "causale": causale,
            "conto": conto,
            **campi,
        }
        return services.salva_riga(evento, fase, dati, utente=utente)

    return crea


@pytest.fixture
def quota():
    def salva(evento, fase, utente, voce="CAMPO", numero=1, euro=1, conto="C"):
        campi = {"numero": numero, "quota_cent": euro * 100, "conto": conto}
        services.salva_entrate(evento, fase, {voce: campi}, utente=utente)

    return salva


@pytest.fixture
def al_consuntivo(crea_evento, capocampo):
    """Evento con il preventivo inviato e lo stesso compilatore indicato per il consuntivo."""

    def prepara(**campi):
        utente = capocampo()
        evento = crea_evento(utente, **campi)
        transizioni.indica_compilatore(evento, "PREVENTIVO", utente.capo, utente=utente)
        transizioni.invia(evento, "PREVENTIVO", utente=utente)
        transizioni.indica_compilatore(evento, "CONSUNTIVO", utente.capo, utente=utente)
        return Evento.objects.get(pk=evento.pk), utente

    return prepara
