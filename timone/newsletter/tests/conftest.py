"""OneSignal finto e persone inventate: nessuna prova chiama OneSignal davvero."""

import datetime
import time
import uuid

import pytest
from django.utils import timezone

from timone.core.anno import anno_scout
from timone.newsletter import client, services, sincronizzazione
from timone.newsletter.models import AppOneSignal
from timone.pubblici.models import Pubblico, SocioGiovane

from .onesignal_finto import OneSignalFinto

CHIAVE = "os_v2_app_chiave-segreta-di-prova"


@pytest.fixture(autouse=True)
def senza_attese(monkeypatch, settings, tmp_path):
    attese = []
    monkeypatch.setattr(time, "sleep", attese.append)
    settings.TIMONE_CHIAVE_CIFRATURA = "chiave-di-prova"
    settings.SCHEDULER_BATTITO = tmp_path / "battito"
    return attese


@pytest.fixture
def servizi(monkeypatch):
    """App OneSignal -> servizio finto: ogni app ha i suoi iscritti."""
    finti: dict[str, OneSignalFinto] = {}
    vero = client.ClientOneSignal

    def crea(app_id, chiave, attese=(), trasporto=None):
        return vero(app_id, chiave, attese, finti[str(app_id)].trasporto)

    monkeypatch.setattr(client, "ClientOneSignal", crea)
    return finti


@pytest.fixture
def segretaria(crea_utente):
    return crea_utente("SEGRETERIA")


@pytest.fixture
def amministratore(crea_utente):
    return crea_utente("ADMIN")


@pytest.fixture
def crea_app(servizi, amministratore):
    def crea(destinatari="CAPI", *, allineata=True, nome=""):
        app = AppOneSignal(
            nome=nome or f"App {destinatari}", app_id=uuid.uuid4(), destinatari=destinatari
        )
        services.salva_app(app, chiave=CHIAVE, utente=amministratore)
        servizi[str(app.app_id)] = OneSignalFinto()
        if allineata:
            AppOneSignal.objects.filter(pk=app.pk).update(
                allineata_il=timezone.now() - datetime.timedelta(days=60)
            )
            app.refresh_from_db()
        return app

    return crea


@pytest.fixture
def app(crea_app):
    return crea_app()


@pytest.fixture
def onesignal(app, servizi):
    return servizi[str(app.app_id)]


@pytest.fixture
def aggiorna(segretaria):
    """Un giro completo dello scheduler, come di notte."""

    def fai(app):
        app.refresh_from_db()
        services.aggiorna_adesso(app, utente=segretaria)
        sincronizzazione.aggiorna_newsletter()
        app.refresh_from_db()
        return app

    return fai


@pytest.fixture
def crea_giovane(crea_capo):
    gruppo = crea_capo(attivo=False, email="").codice_valido.censimenti.get().gruppo

    def crea(n, **campi):
        dati = {
            "nome": f"Rover{n}",
            "cognome": "Prova",
            "sesso": "M",
            "email": f"rs{n}@example.com",
            "data_nascita": timezone.localdate() - datetime.timedelta(days=365 * 18),
            "anno_scout": anno_scout(),
            "ultimo_import_il": timezone.now(),
            "gruppo": gruppo,
        }
        return SocioGiovane.objects.create(codice_socio=str(8_000_000 + n), **{**dati, **campi})

    return crea


@pytest.fixture
def pubblico(db):
    return Pubblico.objects.create(
        nome="Capi censiti", criteri={"blocchi": [{"anno": ["CORRENTE"]}]}
    )
