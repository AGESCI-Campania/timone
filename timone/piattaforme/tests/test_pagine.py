"""Ruolo tecnico, pagine, lavoro di gruppo e avvisi (D-81)."""

import datetime
import re
import zoneinfo

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone

from timone.accounts import permessi
from timone.accounts.models import Ruolo
from timone.accounts.ruoli import allinea_ruoli_globali
from timone.core.menu import _SEZIONI
from timone.core.models import Storico
from timone.piattaforme import avvisi, servizi
from timone.piattaforme.models import Presa, Rinvio
from timone.piattaforme.quadro import componi

QUADRO = "/piattaforme/"
PLANCIA = "/piattaforme/plancia/"
ROMA = zoneinfo.ZoneInfo("Europe/Rome")


@pytest.fixture
def indietro(server, pubblicate):
    """A Plancia manca una correzione di Redis."""
    server(plancia={"applicativi": {"redis": "8.8.4"}})


REDIS = ("plancia", "redis", "8.8.6")


# --- Il ruolo -----------------------------------------------------------------------------


def test_ruolo_dal_gruppo_di_sestante(crea_utente):
    utente = crea_utente()
    allinea_ruoli_globali(utente, ["tecnici"])
    assert set(utente.ruoli.attivi().values_list("tipo", flat=True)) == {"TECNICO"}
    allinea_ruoli_globali(utente, ["tecnici", "segreteria"])
    assert set(utente.ruoli.attivi().values_list("tipo", flat=True)) == {"TECNICO", "SEGRETERIA"}
    allinea_ruoli_globali(utente, [])
    assert not utente.ruoli.attivi().exists()


def test_timone_non_puo_assegnarlo(crea_utente):
    with pytest.raises(IntegrityError), transaction.atomic():
        Ruolo.objects.create(utente=crea_utente(), tipo="TECNICO", origine="SEGRETERIA")


def test_chi_entra(client, entra, crea_utente, server, pubblicate):
    for pagina in (QUADRO, PLANCIA):
        client.logout()
        assert client.get(pagina).status_code == 302
        for ruolo in ("SEGRETERIA", "IRO", "RR"):
            assert entra(crea_utente(ruolo)).get(pagina).status_code == 403
            assert client.post(pagina, {"azione": "prendi"}).status_code == 403
        for ruolo in ("TECNICO", "ADMIN"):
            assert entra(crea_utente(ruolo)).get(pagina).status_code == 200


def test_il_tecnico_apre_solo_le_sue_pagine(entra, crea_utente, server, pubblicate):
    tecnico = crea_utente("TECNICO")
    client = entra(tecnico)
    assert client.get("/impostazioni/aggiornamenti/").status_code == 200
    visibili = {s.url_name for s in _SEZIONI.values() if s.visibile(tecnico)}
    senza_ruoli = crea_utente()
    assert visibili - {s.url_name for s in _SEZIONI.values() if s.visibile(senza_ruoli)} == {
        "piattaforme:quadro"
    }
    for nome in ("core:impostazioni", "core:testi", "core:mailpit", "accounts:utenti"):
        assert client.get(reverse(nome)).status_code == 403, nome
    assert not permessi.e_segreteria(tecnico) and not permessi.e_amministratore(tecnico)
    assert not permessi.puo_impersonare(tecnico, senza_ruoli)


def test_la_segreteria_non_entra_al_posto_di_un_tecnico(crea_utente):
    tecnico = crea_utente("TECNICO")
    assert not permessi.puo_impersonare(crea_utente("SEGRETERIA"), tecnico)
    admin = crea_utente("ADMIN")
    assert permessi.puo_impersonare(admin, tecnico)
    tecnico.utente_reale = admin
    assert not permessi.e_tecnico(tecnico)


# --- Le pagine ----------------------------------------------------------------------------


def test_pagine(entra, crea_utente, indietro):
    client = entra(crea_utente("TECNICO"))
    assert "1 da aggiornare" in client.get(QUADRO).content.decode()
    for codice in ("timone", "tana", "plancia", "sestante", "frontend", "tema"):
        testo = client.get(f"{QUADRO}{codice}/").content.decode()
        assert not re.search(r"\sstyle=|\sonclick=|<style|<script>", testo)
        assert ("scripts/aggiorna.sh" in testo) == (codice in ("sestante", "frontend"))
        assert ("Apri Aggiornamenti" in testo) == (codice in ("timone", "tana", "plancia"))
    assert client.get(f"{QUADRO}altro/").status_code == 404


def test_errori_del_server_senza_html(entra, crea_utente, server, pubblicate):
    server(plancia={"errori": ["<script>alert(1)</script>"]})
    testo = entra(crea_utente("TECNICO")).get(PLANCIA).content.decode()
    assert "&lt;script&gt;alert(1)" in testo and "<script>alert" not in testo


def test_richiesta_da_copiare(indietro):
    riga = componi().riga("plancia")
    testo = servizi.richiesta(riga, riga.aperte[0])
    for parte in ("AGESCI-Campania/plancia", "8.8.4", "8.8.6", "https://endoflife.date/redis"):
        assert parte in testo


def test_me_ne_occupo_io(entra, crea_utente, indietro):
    tecnico, altro = crea_utente("TECNICO"), crea_utente("TECNICO")
    dati = {"azione": "prendi", "voce": "redis", "versione": "8.8.6"}
    testo = entra(tecnico).post(PLANCIA, dati, follow=True).content.decode()
    assert f"Se ne occupa <strong>{tecnico.nome_visibile}" in testo
    assert "presa in carico" in testo and testo.count(tecnico.nome_visibile) >= 2
    assert tecnico.email not in testo.partition("<main")[2].partition("</main>")[0]
    with pytest.raises(ValidationError):
        servizi.prendi(*REDIS, utente=altro)
    servizi.lascia(*REDIS, utente=altro)
    servizi.prendi(*REDIS, utente=altro)
    assert Presa.objects.filter(chiuso_il__isnull=True).get().utente == altro
    azioni = list(Storico.objects.order_by("pk").values_list("azione", "utente"))
    assert azioni[-3:] == [
        ("piattaforme.presa", tecnico.pk),
        ("piattaforme.lasciata", altro.pk),
        ("piattaforme.presa", altro.pk),
    ]


def test_non_importante_vale_per_una_versione(crea_utente, indietro, pubblicate):
    tecnico, domani = crea_utente("TECNICO"), timezone.localdate() + datetime.timedelta(days=1)
    servizi.rinvia(*REDIS, motivo="Dopo il campo", riparlarne_il=domani, utente=tecnico)
    assert componi().riga("plancia").aperte == []
    assert componi().riga("plancia").riepilogo_applicativi[0] == "1 rimandato"
    pubblicate(redis=[{"serie": "8.8", "ultima": "8.8.7", "fine": ""}])
    assert [v.ultima for v in componi().riga("plancia").aperte] == ["8.8.7"]


def test_rimandare_la_serie_lascia_le_correzioni(crea_utente, server, pubblicate):
    server(sestante={"applicativi": {"authentik": "2026.8.6"}})
    servizi.rinvia(
        "sestante",
        "authentik-serie",
        "2026.11.1",
        motivo="Aspettiamo",
        riparlarne_il=timezone.localdate() + datetime.timedelta(days=60),
        utente=crea_utente("TECNICO"),
    )
    assert [v.ultima for v in componi().riga("sestante").aperte] == ["2026.8.7"]


def test_il_rinvio_scade_e_si_puo_rifare(crea_utente, indietro):
    tecnico, oggi = crea_utente("TECNICO"), timezone.localdate()
    dati = {"motivo": "x", "riparlarne_il": oggi + datetime.timedelta(days=1), "utente": tecnico}
    servizi.rinvia(*REDIS, **dati)
    Rinvio.objects.update(riparlarne_il=oggi)
    assert len(componi().riga("plancia").aperte) == 1
    servizi.rinvia(*REDIS, **dati)
    servizi.riapri(*REDIS, utente=tecnico)
    assert len(componi().riga("plancia").aperte) == 1


@pytest.mark.parametrize(("motivo", "giorni"), [("", 5), ("x", 0), ("x", 184)])
def test_limiti_del_rinvio(crea_utente, indietro, motivo, giorni):
    quando = timezone.localdate() + datetime.timedelta(days=giorni)
    with pytest.raises(ValidationError):
        servizi.rinvia(*REDIS, motivo=motivo, riparlarne_il=quando, utente=crea_utente("TECNICO"))
    assert not Rinvio.objects.exists()


def test_invii_sbagliati(entra, crea_utente, indietro):
    client = entra(crea_utente("TECNICO"))
    vecchia = {"azione": "prendi", "voce": "redis", "versione": "8.8.5"}
    assert "è cambiata" in client.post(PLANCIA, vecchia, follow=True).content.decode()
    client.post(PLANCIA, {"azione": "prendi", "voce": "versione", "versione": "v2.0.0"})
    client.post(PLANCIA, {"azione": "rinvia", "voce": "redis", "versione": "8.8.6"})
    assert not Presa.objects.exists() and not Rinvio.objects.exists()
    assert client.post(PLANCIA, {"azione": "altro"}).status_code == 404


# --- Avvisi -------------------------------------------------------------------------------


@pytest.fixture
def giro(settings, monkeypatch, django_capture_on_commit_callbacks, mailoutbox):
    """giro(data) -> email partite in quel giro dello scheduler."""
    settings.AGGIORNAMENTI_CONTROLLO_RELEASE = True

    def fai(quando):
        monkeypatch.setattr(
            avvisi.timezone,
            "localtime",
            lambda valore=None, fuso=None: (valore or quando).astimezone(fuso or ROMA),
        )
        prima = len(mailoutbox)
        with django_capture_on_commit_callbacks(execute=True):
            avvisi.giro()
        return mailoutbox[prima:]

    return fai


SABATO = datetime.datetime(2027, 1, 9, 9, tzinfo=ROMA)
SETTIMANA = datetime.timedelta(days=7)


def test_riepilogo_del_sabato(crea_utente, giro, indietro, pubblicate):
    persone = [crea_utente("TECNICO"), crea_utente("ADMIN")]
    spento = crea_utente("TECNICO")
    servizi.scegli_avvisi(spento, False)
    crea_utente("SEGRETERIA")
    assert giro(SABATO - datetime.timedelta(days=1)) == []
    assert giro(SABATO - datetime.timedelta(hours=3)) == []
    partite = giro(SABATO)
    assert {e.to[0] for e in partite} == {p.email for p in persone}
    assert "Plancia: Redis 8.8.6" in partite[0].body
    assert giro(SABATO) == []  # una volta sola
    assert giro(SABATO + SETTIMANA) == []  # niente di nuovo
    pubblicate(redis=[{"serie": "8.8", "ultima": "8.8.7", "fine": ""}])
    assert len(giro(SABATO + 2 * SETTIMANA)) == 2


def test_backup_mancante_subito_e_una_volta(crea_utente, giro, server, pubblicate):
    crea_utente("TECNICO")
    lunedi = SABATO + datetime.timedelta(days=2)
    assert giro(lunedi) == []
    vecchio = timezone.now() - datetime.timedelta(days=3)
    server(tana={"backup": {"quando": vecchio.isoformat(), "byte": 1}})
    (partita,) = giro(lunedi)
    assert "Tana" in partita.subject
    assert giro(lunedi) == []
    server()
    assert giro(lunedi) == []  # il backup è tornato
    ancora = vecchio + datetime.timedelta(hours=1)
    server(tana={"backup": {"quando": ancora.isoformat(), "byte": 1}})
    assert len(giro(lunedi)) == 1


def test_il_sabato_dice_se_il_server_tace(crea_utente, giro, server, pubblicate):
    crea_utente("TECNICO")
    server(ore=48)
    (partita,) = giro(SABATO)
    assert "non manda più" in partita.body


def test_spegnere_gli_avvisi(entra, crea_utente, server, pubblicate):
    tecnico = crea_utente("TECNICO")
    client = entra(tecnico)
    client.post(QUADRO, {"avvisi": "spenti"})
    assert not servizi.avvisi_accesi(tecnico)
    client.post(QUADRO, {"avvisi": "accesi"})
    assert servizi.avvisi_accesi(tecnico)
