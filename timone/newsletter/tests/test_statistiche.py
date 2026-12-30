"""Statistiche: per persona solo i capi; di Rover e Scolte solo totali, mai sotto i 5 (D-54, D-76)."""

import datetime

import pytest
from django.apps import apps
from django.utils import timezone

from timone.newsletter import statistiche
from timone.newsletter.models import (
    AppOneSignal,
    Escluso,
    EsitoCapo,
    Invio,
    Iscritto,
    TotaleInvio,
)
from timone.organizzazione.models import Gruppo, Zona
from timone.pubblici.models import SocioGiovane

from .onesignal_finto import csv_gz

pytestmark = pytest.mark.django_db


def messaggio(id_="m1", giorni=8, **campi):
    quando = int((timezone.now() - datetime.timedelta(days=giorni)).timestamp())
    return {
        "id": id_,
        "name": f"Notiziario {id_}",
        "included_segments": ["Capi censiti"],
        "queued_at": quando,
        "completed_at": quando,
        "remaining": 0,
        "platform_delivery_stats": {
            "email": {"successful": 20, "received": 20, "unique_opens": 10, "unique_clicks": 5}
        },
        **campi,
    }


def file_eventi(app, aperti=(), cliccati=(), disiscritti=()):
    righe = [
        (str(i.identificativo), "1", i.email in aperti, i.email in cliccati, i.email in disiscritti)
        for i in Iscritto.objects.filter(app=app)
    ]
    return csv_gz(("External ID", "Delivered", "Opened", "Clicked", "Unsubscribed"), righe)


@pytest.fixture
def capi_letti(app, onesignal, aggiorna, crea_capo):
    capi = [crea_capo(email=f"c{n}@example.org") for n in range(6)]
    aggiorna(app)
    onesignal.messaggi = [messaggio()]
    onesignal.eventi["m1"] = file_eventi(
        app, aperti=("c0@example.org",), disiscritti=("c5@example.org",)
    )
    aggiorna(app)
    return capi


def test_capi_per_persona(app, capi_letti):
    invio = Invio.objects.get()
    assert (invio.inviati, invio.aperture, invio.dettaglio) == (20, 10, "LETTO")
    primo = EsitoCapo.objects.get(capo=capi_letti[0])
    assert (primo.consegnato, primo.aperto, primo.cliccato) == (True, True, False)
    assert Escluso.objects.get(capo=capi_letti[5]).fonte == Escluso.Fonte.INVIO
    zona = TotaleInvio.objects.get(zona="ZONA PROVA", gruppo="")
    assert zona.iscritti == Iscritto.objects.count() and zona.aperture == 1


def test_il_dettaglio_aspetta_7_giorni(app, onesignal, aggiorna):
    onesignal.messaggi = [messaggio(giorni=6)]
    onesignal.eventi["m1"] = file_eventi(app)
    aggiorna(app)
    assert Invio.objects.get().dettaglio == "IN_ATTESA"
    assert not any("export_events" in p for _, p, _ in onesignal.richieste)


def test_file_non_leggibile_o_scaduto(app, onesignal, aggiorna):
    onesignal.messaggi = [messaggio("a"), messaggio("b"), messaggio("c", giorni=33)]
    onesignal.eventi["a"] = csv_gz(("x", "y"), [("1", "2")])
    aggiorna(app)
    assert dict(Invio.objects.values_list("messaggio_id", "dettaglio")) == {
        "a": "NON_LEGGIBILE",
        "b": "NON_DISPONIBILE",
        "c": "NON_DISPONIBILE",
    }
    assert app.problema == ""


def test_senza_colonna_delle_aperture_non_si_inventa(app, onesignal, aggiorna, crea_capo):
    capo = crea_capo()
    aggiorna(app)
    onesignal.messaggi = [messaggio()]
    chi = str(Iscritto.objects.get(capo=capo).identificativo)
    onesignal.eventi["m1"] = csv_gz(("external_id", "clicked"), [(chi, "true")])
    aggiorna(app)
    esito = EsitoCapo.objects.get(capo=capo)
    assert esito.aperto is None and esito.cliccato is True
    assert TotaleInvio.objects.filter(aperture__isnull=False).count() == 0


@pytest.fixture
def rover(crea_app, servizi, aggiorna, crea_giovane):
    """Tre zone: A con due gruppi da 6 e 5 persone, B con 6, C con 2."""
    app = crea_app("RS")
    zone = {z: Zona.objects.create(nome=f"ZONA {z}") for z in "ABC"}
    persone = 0
    for zona, gruppo, quanti in (("A", 1, 6), ("A", 2, 5), ("B", 3, 6), ("C", 4, 2)):
        g = Gruppo.objects.create(ordinale=f"R{gruppo}", nome=f"RS {gruppo}", zona=zone[zona])
        for _ in range(quanti):
            crea_giovane(persone, gruppo=g)
            persone += 1
    aggiorna(app)
    finto = servizi[str(app.app_id)]
    finto.messaggi = [messaggio()]
    finto.eventi["m1"] = file_eventi(app, aperti=("rs0@example.com", "rs17@example.com"))
    aggiorna(app)
    return app


def test_rover_e_scolte_solo_totali(rover):
    assert not EsitoCapo.objects.exists()
    righe = {(t.zona, t.gruppo): t.iscritti for t in TotaleInvio.objects.all()}
    # C ha 2 iscritti e si ricaverebbe per differenza: sparisce anche B, la più piccola
    assert righe == {("ZONA A", ""): 11, ("ZONA A", "RS 1 (R1)"): 6, ("ZONA A", "RS 2 (R2)"): 5}


def test_nessuna_tabella_collega_rover_e_scolte_alle_aperture():
    """Chi ha aperto non si può nemmeno salvare: nessun modello con gli esiti punta a loro."""
    con_esiti = [
        m
        for m in apps.get_app_config("newsletter").get_models()
        if {f.name for f in m._meta.get_fields()} & {"aperto", "cliccato"}
    ]
    assert con_esiti == [EsitoCapo]
    collegati = {f.related_model for m in con_esiti for f in m._meta.get_fields() if f.is_relation}
    assert SocioGiovane not in collegati and Iscritto not in collegati


def test_un_gruppo_piccolo_nasconde_anche_il_vicino():
    righe = [
        TotaleInvio(zona="A", gruppo=g, iscritti=n)
        for g, n in (("", 20), ("x", 3), ("y", 7), ("z", 10))
    ]
    assert [t.gruppo for t in statistiche.senza_piccoli_numeri(righe)] == ["", "z"]
    righe = [
        TotaleInvio(zona="A", gruppo=g, iscritti=n)
        for g, n in (("", 17), ("x", 3), ("y", 4), ("z", 10))
    ]
    assert [t.gruppo for t in statistiche.senza_piccoli_numeri(righe)] == ["", "z"]


def test_la_redazione_non_vede_i_piccoli_numeri_dei_capi(app, capi_letti, crea_utente, segretaria):
    Invio.objects.update(inviati=4)
    TotaleInvio.objects.update(iscritti=4)
    invio, redazione = Invio.objects.get(), crea_utente("REDAZIONE_NEWSLETTER")
    assert statistiche.totali_visibili(invio, redazione) == []
    assert statistiche.riga(invio, redazione)["nascosto"]
    assert statistiche.totali_visibili(invio, segretaria)
    assert not statistiche.riga(invio, segretaria)["nascosto"]
    assert not statistiche.esiti_visibili(redazione).exists()
    assert statistiche.esiti_visibili(segretaria).exists()


def test_dopo_24_mesi_restano_solo_i_totali(app, capi_letti, segretaria):
    Invio.objects.update(inviato_il=timezone.now() - datetime.timedelta(days=700))
    assert statistiche.elimina_scaduti() == 0
    Invio.objects.update(inviato_il=timezone.now() - datetime.timedelta(days=732))
    assert not statistiche.esiti_visibili(segretaria).exists()
    assert statistiche.elimina_scaduti() > 0
    assert not EsitoCapo.objects.exists() and TotaleInvio.objects.exists()


def test_un_errore_nelle_statistiche_non_ferma_gli_iscritti(app, onesignal, aggiorna, crea_capo):
    import httpx

    crea_capo(email="nuovo@example.org")
    onesignal.guasti["GET", "/notifications"] = [httpx.Response(403, json={})]
    aggiorna(app)
    assert app.problema == "" and "permette" in app.problema_statistiche
    assert onesignal.di("nuovo@example.org")
    aggiorna(app)
    assert AppOneSignal.objects.get().problema_statistiche == ""


def test_riassunto(app, capi_letti, segretaria):
    dati = statistiche.riassunto(Invio.objects.all(), segretaria)
    assert (
        dati["segmenti"][0]["nome"] == "Capi censiti" and dati["segmenti"][0]["aperture"] == "50%"
    )
    assert dati["zone"][0]["nome"] == "ZONA PROVA" and len(dati["mesi"]) == 1
