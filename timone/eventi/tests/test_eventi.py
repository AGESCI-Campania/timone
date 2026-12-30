"""Eventi: codici BuonaCaccia, capicampo, deleghe, convalida, unione, permessi."""

import datetime

import pytest
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone

from timone.accounts.models import User
from timone.centri.models import CentroDiCosto
from timone.core import notifiche, storico
from timone.eventi import buonacaccia, dati, impostazioni, services
from timone.eventi.models import DelegaEvento, Evento, ImpostazioniEventi, TipoEvento
from timone.eventi.services import Persona, RegolaViolata
from timone.eventi.visibilita import soggetti, vede_il_modulo, visibili

OGGI = datetime.date.today()
IBAN = "IT60X0542811101000000123456"  # esempio pubblico, non è di nessuno


@pytest.fixture
def segreteria(crea_utente):
    return crea_utente("SEGRETERIA")


@pytest.fixture
def crea_evento(segreteria):
    def crea(*capi, al=OGGI, **campi):
        dati_evento = {"titolo": "Campo di prova", "dal": al, "al": al, **campi}
        persone = [Persona(c, f"file{c.pk}@example.org") for c in capi]
        return services.salva_evento(None, dati_evento, persone, utente=segreteria)

    return crea


def entrato(utente):
    utente.last_login = timezone.now()
    utente.save()
    return utente


# --- BuonaCaccia -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "indirizzo",
    [
        "https://buonacaccia.net/event.aspx?e=123",
        "http://www.BuonaCaccia.net/Event.ASPX?E=123",
        "buonacaccia.agesci.it/EVENT.aspx?e=123&x=1",
    ],
)
def test_codice_dal_link(indirizzo):
    assert buonacaccia.concilia("", indirizzo) == "123"
    assert buonacaccia.concilia("123", indirizzo) == "123"
    with pytest.raises(ValueError, match="due eventi diversi"):
        buonacaccia.concilia("124", indirizzo)


@pytest.mark.parametrize(
    "indirizzo",
    [
        "https://buonacaccia.net.example.org/event.aspx?e=1",
        "https://buonacaccia.net/altro.aspx?e=1",
        "https://buonacaccia.net/event.aspx",
        "javascript://buonacaccia.net/event.aspx?e=1",
        "https://buonacaccia.net/event.aspx?e=abc",
    ],
)
def test_link_non_valido(indirizzo):
    with pytest.raises(ValueError):
        buonacaccia.codice_dal_link(indirizzo)


def test_link_dal_codice(db):
    evento = Evento(codice_buonacaccia="77")
    assert evento.link_buonacaccia == "https://buonacaccia.net/event.aspx?e=77"
    ImpostazioniEventi.objects.update(url_buonacaccia="https://buonacaccia.agesci.it/x?e=")
    assert evento.link_buonacaccia == "https://buonacaccia.agesci.it/x?e=77"


# --- Tipi ------------------------------------------------------------------------------------


def test_tipi_iniziali_ripetibili(db):
    dati.carica_tipi()
    assert TipoEvento.objects.count() == len(dati.TIPI) == 17
    foca = set(TipoEvento.objects.filter(variante="FOCA").values_list("codice", flat=True))
    assert foca == {
        "cfa",
        "cfm-lc",
        "cfm-eg",
        "cfm-rs",
        "campo-capi-gruppo",
        "stage-capi-gruppo-2g",
        "stage-capi-gruppo-1g",
    }
    TipoEvento.objects.filter(codice="ross").update(nome="Route ROSS", variante="FOCA")
    dati.carica_tipi()
    assert TipoEvento.objects.count() == 17
    assert TipoEvento.objects.get(codice="ross").nome == "Route ROSS"


# --- Capicampo e accesso ---------------------------------------------------------------------


def test_accesso_dei_capicampo(
    crea_evento, crea_capo, crea_utente, monkeypatch, django_capture_on_commit_callbacks
):
    arrivati = []
    monkeypatch.setattr(notifiche, "CANALI", [lambda u, a: arrivati.append((u.pk, a.url))])
    senza_account, con_account = crea_capo(), crea_utente()
    with django_capture_on_commit_callbacks(execute=True):
        evento = crea_evento(senza_account, con_account.capo)
    nuovo = User.objects.get(capo=senza_account)
    assert nuovo.email == f"file{senza_account.pk}@example.org"
    con_account_email = con_account.email
    con_account.refresh_from_db()
    assert con_account.email == con_account_email
    # Chi è nuovo riceve l'invito, non l'avviso
    ai_capi = [a for a in arrivati if a[0] in (nuovo.pk, con_account.pk)]
    assert ai_capi == [(con_account.pk, reverse("bilanci:evento", args=[evento.pk]))]


def test_email_gia_usata_blocca_tutto(crea_capo, crea_utente, segreteria):
    altro = crea_utente()
    with pytest.raises(RegolaViolata, match="un altro capo"):
        services.salva_evento(
            None, {"titolo": "X"}, [Persona(crea_capo(), altro.email)], utente=segreteria
        )
    assert not Evento.objects.exists()


def test_al_massimo_due_capicampo_diversi(crea_evento, crea_capo, segreteria):
    a, b, c = crea_capo(), crea_capo(), crea_capo()
    with pytest.raises(RegolaViolata):
        crea_evento(a, a)
    evento = crea_evento(a, b)
    with pytest.raises(RegolaViolata, match="già due"):
        services.imposta_capicampo(
            evento, [Persona(c, "c@example.org")], utente=segreteria, togli_altri=False
        )
    with pytest.raises(IntegrityError), transaction.atomic():
        evento.capicampo.create(capo=c, posto=1)


def test_scadenze_in_ordine(crea_evento):
    with pytest.raises(RegolaViolata, match="successiva"):
        crea_evento(scadenza_preventivo=OGGI, scadenza_consuntivo=OGGI)


# --- Deleghe ---------------------------------------------------------------------------------


def test_delega_invita_e_vale_dal_primo_accesso(crea_evento, crea_utente, crea_capo):
    capocampo, delegato = crea_utente(), crea_capo()
    evento = crea_evento(capocampo.capo)
    delega = services.delega(evento, delegato, utente=capocampo)
    utente = User.objects.get(capo=delegato)
    assert utente.email == delegato.email and not delega.email_da_indicare
    assert delegato not in soggetti(evento)
    entrato(utente)
    assert delegato in soggetti(evento)


def test_il_delegato_non_delega(crea_evento, crea_utente, crea_capo):
    capocampo, delegato = crea_utente(), entrato(crea_utente())
    evento = crea_evento(capocampo.capo)
    services.delega(evento, delegato.capo, utente=capocampo)
    with pytest.raises(RegolaViolata, match="solo un capocampo"):
        services.delega(evento, crea_capo(), utente=delegato)
    with pytest.raises(RegolaViolata, match="già una delega"):
        services.delega(evento, crea_capo(), utente=capocampo)


def test_delega_con_email_di_altri_va_alla_segreteria(
    crea_evento,
    crea_utente,
    crea_capo,
    segreteria,
    monkeypatch,
    django_capture_on_commit_callbacks,
):
    arrivati = []
    monkeypatch.setattr(notifiche, "CANALI", [lambda u, a: arrivati.append((u.pk, a.url))])
    capocampo, altro = crea_utente(), crea_utente()
    delegato = crea_capo(email=altro.email)
    evento = crea_evento(capocampo.capo)
    with django_capture_on_commit_callbacks(execute=True):
        delega = services.delega(evento, delegato, utente=capocampo)
    assert delega.email_da_indicare and not User.objects.filter(capo=delegato).exists()
    assert (segreteria.pk, reverse("eventi:deleghe")) in arrivati
    with pytest.raises(RegolaViolata, match="un'altra persona"):
        services.sistema_delega(delega, altro.email, utente=segreteria)
    services.sistema_delega(delega, "libera@example.org", utente=segreteria)
    delega.refresh_from_db()
    assert not delega.email_da_indicare
    assert User.objects.get(capo=delegato).email == "libera@example.org"


def test_delega_scade_90_giorni_dopo_la_fine(crea_evento, crea_utente):
    capocampo, delegato = crea_utente(), entrato(crea_utente())
    evento = crea_evento(capocampo.capo)
    delega = services.delega(evento, delegato.capo, utente=capocampo)
    for giorni, valida in ((90, True), (91, False)):
        fine = OGGI - datetime.timedelta(days=giorni)
        Evento.objects.filter(pk=evento.pk).update(dal=fine, al=fine)
        assert visibili(delegato).exists() is valida
        services.chiudi_deleghe_scadute()
        delega.refresh_from_db()
        assert (delega.chiusa_il is None) is valida
    assert delega.motivo_chiusura == "SCADUTA"
    with pytest.raises(RegolaViolata, match="90 giorni"):
        services.delega(evento, delegato.capo, utente=capocampo)


def test_togliere_il_capocampo_chiude_la_sua_delega(crea_evento, crea_utente, segreteria):
    uno, due, delegato = crea_utente(), crea_utente(), entrato(crea_utente())
    evento = crea_evento(uno.capo, due.capo)
    services.delega(evento, delegato.capo, utente=uno)
    services.imposta_capicampo(evento, [Persona(due.capo, "")], utente=segreteria)
    assert DelegaEvento.objects.get().motivo_chiusura == "CAPOCAMPO_TOLTO"
    assert not visibili(uno).exists() and not visibili(delegato).exists()
    assert visibili(due).exists()


def test_revoca_solo_chi_ha_dato_la_delega_o_la_segreteria(crea_evento, crea_utente, segreteria):
    uno, due, delegato = crea_utente(), crea_utente(), entrato(crea_utente())
    evento = crea_evento(uno.capo, due.capo)
    delega = services.delega(evento, delegato.capo, utente=uno)
    for estraneo in (due, delegato):
        with pytest.raises(RegolaViolata):
            services.revoca_delega(delega, utente=estraneo)
    services.revoca_delega(delega, utente=segreteria)
    assert not visibili(delegato).exists()


# --- Eventi creati dai capi ------------------------------------------------------------------


def test_convalida_e_unione(crea_evento, crea_utente, segreteria, monkeypatch):
    spostati = []
    monkeypatch.setattr(services, "UNIONE", [lambda da, a, utente: spostati.append((da.pk, a.pk))])
    capo = crea_utente()
    provvisorio = services.crea_provvisorio("Campetto", utente=capo)
    giusto = crea_evento()
    assert provvisorio in visibili(segreteria) and not visibili(crea_utente("IRO")).filter(
        pk=provvisorio.pk
    )
    with pytest.raises(RegolaViolata, match="segreteria"):
        services.unisci(provvisorio, giusto, utente=capo)
    with pytest.raises(RegolaViolata, match="da convalidare"):
        services.unisci(giusto, provvisorio, utente=segreteria)
    services.unisci(provvisorio, giusto, utente=segreteria)
    provvisorio.refresh_from_db()
    assert provvisorio.unito_a == giusto and spostati == [(provvisorio.pk, giusto.pk)]
    assert provvisorio not in visibili(segreteria)
    altro = services.crea_provvisorio("Altro", utente=capo)
    services.convalida(altro, utente=segreteria)
    assert altro in visibili(crea_utente("IRO"))


# --- Visibilità ------------------------------------------------------------------------------


def test_visibilita_per_ruolo(crea_evento, crea_utente, segreteria):
    centro = CentroDiCosto.objects.create(codice="EG", nome="Branca E/G")
    altro_centro = CentroDiCosto.objects.create(codice="RS", nome="Branca R/S", padre=centro)
    capocampo = crea_utente()
    evento = crea_evento(capocampo.capo, centro=centro)
    crea_evento(titolo="Un altro")
    for ruolo in ("SEGRETERIA", "ADMIN", "IRO", "RR"):
        assert visibili(crea_utente(ruolo)).count() == 2
    assert list(visibili(capocampo)) == [evento]
    assert list(visibili(crea_utente("INCARICATO_CDC", centro=centro))) == [evento]
    for utente in (
        crea_utente(),
        crea_utente("REDAZIONE_NEWSLETTER"),
        crea_utente("INCARICATO_CDC", centro=altro_centro),
    ):
        assert not visibili(utente).exists() and not vede_il_modulo(utente)


PAGINE = (
    "nuovo",
    "carica",
    "modello",
    "da_convalidare",
    "deleghe",
    "tipi",
    "tipo_nuovo",
    "impostazioni",
)


@pytest.mark.parametrize("pagina", PAGINE)
def test_pagine_solo_per_la_segreteria(pagina, entra, crea_utente, segreteria, client):
    indirizzo = reverse(f"eventi:{pagina}")
    assert client.get(indirizzo).status_code == 302
    assert entra(crea_utente("IRO")).get(indirizzo).status_code == 403
    assert entra(segreteria).get(indirizzo).status_code == 200


def test_creazione_e_correzione_dalla_pagina(entra, segreteria, crea_capo):
    client, uno, due = entra(segreteria), crea_capo(), crea_capo()
    campi = {
        "titolo": "Route",
        "link": "https://buonacaccia.net/event.aspx?e=55",
        "socio_1": uno.codice_socio,
        "email_1": uno.email,
    }
    risposta = client.post(reverse("eventi:nuovo"), campi)
    evento = Evento.objects.get()
    assert risposta.url == reverse("bilanci:evento", args=[evento.pk])
    assert evento.codice_buonacaccia == "55" and evento.convalidato
    indirizzo = reverse("eventi:modifica", args=[evento.pk])
    assert uno.codice_socio in client.get(indirizzo).text
    client.post(indirizzo, {**campi, "socio_1": due.codice_socio, "email_1": due.email})
    assert [c.capo for c in evento.capicampo.attivi()] == [due]
    sbagliata = client.post(indirizzo, {**campi, "socio_1": "123"})
    assert "non presente in anagrafica" in sbagliata.text


def test_tipo_dalla_pagina(entra, segreteria):
    entra(segreteria).post(
        reverse("eventi:tipo_nuovo"),
        {"nome": "Campo nuovo", "variante": "METODO", "attivo": "on", "ordine": 5},
    )
    tipo = TipoEvento.objects.get()
    assert tipo.codice == "campo-nuovo" and storico.di(tipo).exists()


# --- Impostazioni ----------------------------------------------------------------------------


def test_iban_della_regione_cifrato_e_mai_mostrato(entra, segreteria, settings):
    settings.TIMONE_CHIAVE_CIFRATURA = "prova"
    client, indirizzo = entra(segreteria), reverse("eventi:impostazioni")
    base = {
        "intestatario_regione": "Regione di prova",
        "url_buonacaccia": "https://buonacaccia.net/event.aspx?e=",
    }
    assert "non è valido" in client.post(indirizzo, {**base, "iban": IBAN[:-1] + "7"}).text
    client.post(indirizzo, {**base, "iban": IBAN})
    riga = ImpostazioniEventi.objects.get()
    assert IBAN not in riga.iban_regione_cifrato and impostazioni.iban_regione() == IBAN
    assert IBAN not in client.get(indirizzo).text
    client.post(indirizzo, base)  # vuoto: resta com'è
    assert impostazioni.iban_regione() == IBAN
    client.post(indirizzo, {**base, "togli_iban": "on"})
    assert impostazioni.iban_regione() == ""
    voci = list(storico.di(riga))
    assert {v.azione for v in voci} >= {
        "eventi.iban_regione_cambiato",
        "eventi.iban_regione_tolto",
    }
    assert all(IBAN not in f"{v.descrizione}{v.dettagli}" for v in voci)


def test_senza_segreteria_gli_avvisi_vanno_agli_amministratori(crea_utente):
    """La stessa regola degli inviti: un avviso non si perde perché la segreteria è vuota."""
    from timone.eventi.services import segreteria

    admin = crea_utente("ADMIN")
    assert list(segreteria()) == [admin]
    in_segreteria = crea_utente("SEGRETERIA")
    assert list(segreteria()) == [in_segreteria]


def test_un_evento_unito_nel_frattempo_non_si_corregge(crea_utente, crea_capo):
    """La pagina era aperta quando un'altra persona ha unito l'evento."""
    from timone.eventi import services

    segreteria, capo = crea_utente("SEGRETERIA"), crea_capo()
    origine = services.crea_provvisorio("Provvisorio", utente=segreteria)
    altro = services.salva_evento(None, {"titolo": "Vero"}, [], utente=segreteria)
    services.unisci(origine, altro, utente=segreteria)
    with pytest.raises(services.RegolaViolata):
        services.salva_evento(
            origine, {"titolo": "Corretto"}, [services.Persona(capo, capo.email)], utente=segreteria
        )
    assert not origine.capicampo.exists()
