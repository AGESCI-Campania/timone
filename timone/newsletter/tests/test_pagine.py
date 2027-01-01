"""Pagine: chi le vede e che cosa mostrano. Avvisi di OneSignal: segreto, limiti, ripetizioni."""

import json
import re
import uuid

import httpx
import pytest
from django.urls import reverse
from django.utils import timezone

from timone.core.models import Storico
from timone.newsletter import services, sincronizzazione
from timone.newsletter.models import AppOneSignal, Escluso, EsitoCapo, Invio, Iscritto

from .conftest import CHIAVE

pytestmark = pytest.mark.django_db
SEGRETO = "s" * 40


def url(nome, *args):
    return reverse(f"newsletter:{nome}", args=args)


def html(risposta):
    assert risposta.status_code == 200
    pagina = risposta.content.decode()
    # CSP: nessuno stile o codice inline nei modelli di questa app
    assert not re.search(r"\sstyle=|\son\w+=|<style", pagina)
    return pagina


@pytest.fixture
def invio(app, crea_capo):
    capo = crea_capo(nome="Tizia", cognome="Lettrice")
    invio = Invio.objects.create(
        app=app, messaggio_id="m", nome="Notiziario", inviato_il=timezone.now(), inviati=50,
        consegnati=50, aperture=20, dettaglio="LETTO",
    )  # fmt: skip
    EsitoCapo.objects.create(invio=invio, capo=capo, aperto=True)
    return invio


@pytest.mark.parametrize(
    ("ruoli", "comuni", "segreteria", "admin"),
    [
        (("ADMIN",), 200, 200, 200),
        (("SEGRETERIA",), 200, 200, 403),
        (("REDAZIONE_NEWSLETTER",), 200, 403, 403),
        (("IRO",), 403, 403, 403),
        (("RR",), 403, 403, 403),
        ((), 403, 403, 403),
    ],
)
def test_pagine_per_ruolo(app, invio, crea_utente, entra, ruoli, comuni, segreteria, admin):
    client = entra(crea_utente(*ruoli))
    capo = EsitoCapo.objects.get().capo
    pagine = {
        comuni: [url("panoramica"), url("segmenti"), url("statistiche"), url("invio", invio.pk)],
    }
    for stato, altre in (
        (segreteria, [url("app", app.pk), url("allineamento", app.pk), url("scelte", app.pk)]),
        (segreteria, [url("persone"), url("persona", capo.pk)]),
        (admin, [url("elenco_app"), url("nuova"), url("configura", app.pk)]),
    ):
        pagine.setdefault(stato, []).extend(altre)
    for stato, indirizzi in pagine.items():
        for indirizzo in indirizzi:
            risposta = client.get(indirizzo)
            assert risposta.status_code == stato, indirizzo
            if stato == 200:
                html(risposta)
    if segreteria == 403:
        for nome in ("aggiorna", "procedi", "allineamento", "scelte"):
            assert client.post(url(nome, app.pk)).status_code == 403
    if admin == 403:
        for nome in ("prova", "attiva", "configura"):
            assert client.post(url(nome, app.pk)).status_code == 403
    if comuni == 403:
        assert client.post(url("pubblica")).status_code == 403


def test_la_redazione_non_vede_persone(app, invio, crea_utente, entra):
    redattrice = crea_utente("REDAZIONE_NEWSLETTER")
    client = entra(redattrice)
    for pagina in (url("invio", invio.pk), url("statistiche"), url("panoramica")):
        testo = html(client.get(pagina)).replace(redattrice.email, "")  # la propria, nel menù
        assert "Lettrice" not in testo and "@example" not in testo


def test_avvertenza_sulle_aperture(app, invio, segretaria, entra):
    client = entra(segretaria)
    for pagina in (url("invio", invio.pk), url("statistiche")):
        assert "approssimate" in html(client.get(pagina))
    assert "Lettrice" in html(client.get(url("invio", invio.pk)))


def test_numeri_piccoli_di_minorenni(crea_app, aggiorna, crea_giovane, crea_utente, entra):
    app = crea_app("RS")
    for n in range(3):
        crea_giovane(n)
    aggiorna(app)
    pagina = html(entra(crea_utente("REDAZIONE_NEWSLETTER")).get(url("panoramica")))
    assert "meno di 5" in pagina and "<strong>3</strong>" not in pagina


# --- App e chiavi ----------------------------------------------------------------------------


def test_la_chiave_non_si_rivede_mai(amministratore, entra):
    client = entra(amministratore)
    dati = {"nome": "Capi", "app_id": str(uuid.uuid4()), "destinatari": "CAPI", "chiave": CHIAVE}
    assert client.post(url("nuova"), dati).status_code == 302
    app = AppOneSignal.objects.get()
    assert CHIAVE not in app.chiave_cifrata and sincronizzazione.chiave_di(app) == CHIAVE
    for pagina in (url("elenco_app"), url("configura", app.pk)):
        testo = html(client.get(pagina))
        assert CHIAVE not in testo and app.chiave_cifrata not in testo
    # Nemmeno se il modulo torna indietro con un errore
    assert CHIAVE not in html(client.post(url("configura", app.pk), {**dati, "nome": ""}))
    assert CHIAVE not in str(list(Storico.objects.values()))
    # Lasciata vuota, resta quella di prima
    client.post(url("configura", app.pk), {**dati, "chiave": "", "nome": "Capi 2"})
    app.refresh_from_db()
    assert app.nome == "Capi 2" and sincronizzazione.chiave_di(app) == CHIAVE


def test_chiave_dell_organizzazione_rifiutata(amministratore, entra):
    dati = {"nome": "Capi", "app_id": str(uuid.uuid4()), "destinatari": "CAPI"}
    for chiave in ("os_v2_org_abc", "", "con spazio"):
        html(entra(amministratore).post(url("nuova"), {**dati, "chiave": chiave}))
    assert not AppOneSignal.objects.exists()


def test_app_in_uso_non_cambia_destinatari(app, amministratore, entra):
    dati = {"nome": app.nome, "app_id": str(app.app_id), "destinatari": "RS"}
    assert "già in uso" in html(entra(amministratore).post(url("configura", app.pk), dati))


def test_prova_del_collegamento(app, onesignal, amministratore, entra):
    client = entra(amministratore)
    assert "funziona" in html(client.post(url("prova", app.pk), follow=True))
    assert onesignal.chiavi == {f"Key {CHIAVE}"} and onesignal.scritture == []
    onesignal.guasti["GET", "/segments"] = [httpx.Response(401, json={})]
    assert "non accetta la chiave" in html(client.post(url("prova", app.pk), follow=True))


# --- Percorsi della segreteria --------------------------------------------------------------------


def test_allineamento_dalle_pagine(crea_app, servizi, segretaria, entra, crea_capo):
    app = crea_app(allineata=False)
    finto = servizi[str(app.app_id)]
    finto.aggiungi("ignoto@example.org", tags={"Vecchia": "1"})
    client = entra(segretaria)
    assert "sta leggendo" in html(client.post(url("allineamento", app.pk), follow=True))
    sincronizzazione.aggiorna_newsletter()
    assert "da controllare e confermare" in html(client.get(reverse("home")))
    pagina = html(client.get(url("allineamento", app.pk)))
    assert "ignoto@example.org" in pagina and "Vecchia" in pagina
    pk = app.allineamenti.get().pk
    client.post(
        url("allineamento", app.pk), {"conferma": "1", "allineamento": pk, "etichetta": "Vecchia"}
    )
    sincronizzazione.aggiorna_newsletter()
    app.refresh_from_db()
    assert app.pronta and finto.di("ignoto@example.org").tags == {}


def test_scelta_dalle_pagine(app, aggiorna, segretaria, entra, crea_capo):
    crea_capo(email="casa@example.org", nome="Prima")
    due = crea_capo(email="casa@example.org", nome="Seconda", attivo=False)
    aggiorna(app)
    client = entra(segretaria)
    assert "indirizzi usati da più persone" in html(client.get(reverse("home")))
    assert "Seconda" in html(client.get(url("scelte", app.pk)))
    iscritto = Iscritto.objects.get(da_scegliere=True)
    altro = {"iscritto": iscritto.pk, "persona": segretaria.capo.pk}
    assert "è cambiato" in html(client.post(url("scelte", app.pk), altro, follow=True))
    client.post(url("scelte", app.pk), {"iscritto": iscritto.pk, "persona": due.pk})
    iscritto.refresh_from_db()
    assert iscritto.capo == due


def test_pubblicazione_dalle_pagine(app, pubblico, crea_utente, entra):
    client = entra(crea_utente("REDAZIONE_NEWSLETTER"))
    client.post(url("pubblica"), {"pubblico": pubblico.pk, "app": app.pk})
    segmento = app.segmenti.get()
    assert "In pubblicazione" in html(client.get(url("segmenti")))
    client.post(url("ritira", segmento.pk))
    assert "In ritiro" in html(client.get(url("segmenti")))


def test_avviso_quando_ci_si_ferma(
    app, onesignal, aggiorna, crea_capo, segretaria, entra, django_capture_on_commit_callbacks,
    mailoutbox,
):  # fmt: skip
    capi = [crea_capo() for _ in range(10)]
    aggiorna(app)
    for capo in capi:
        capo.email = ""
        capo.save()
    with django_capture_on_commit_callbacks(execute=True):
        aggiorna(app)
        aggiorna(app)
    assert len(mailoutbox) == 1 and "da controllare" in mailoutbox[0].subject
    assert "vai avanti" in html(entra(segretaria).get(url("app", app.pk)))


# --- Avvisi di OneSignal --------------------------------------------------------------------------


@pytest.fixture
def avvisa(app, client, configura):
    configura(onesignal_segreto=SEGRETO)

    def fai(corpo, *, segreto=f"Bearer {SEGRETO}", app_id=None, **extra):
        if not isinstance(corpo, bytes):
            corpo = json.dumps(corpo).encode()
        return client.post(
            url("eventi", app_id or app.app_id),
            corpo,
            content_type="application/json",
            headers={"Authorization": segreto} if segreto else {},
            **extra,
        ).status_code

    return fai


def evento(chi, tipo="message.email.unsubscribed"):
    return {"event.kind": tipo, "event.id": "e1", "event.external_id": str(chi)}


def test_disiscrizione_ricevuta(app, onesignal, aggiorna, crea_capo, avvisa):
    capo = crea_capo(email="basta@example.org")
    aggiorna(app)
    iscritto = Iscritto.objects.get(capo=capo)
    prima = len(onesignal.richieste)
    assert avvisa(evento(iscritto.identificativo)) == 204
    assert avvisa(evento(iscritto.identificativo)) == 204  # ripetuto: nessun effetto
    assert Escluso.objects.filter(capo=capo).count() == 1
    iscritto.refresh_from_db()
    assert iscritto.stato == "DISISCRITTO" and len(onesignal.richieste) == prima


@pytest.mark.parametrize("segreto", ["", "Bearer ", "Bearer sbagliato", SEGRETO, "Bearer é"])
def test_senza_segreto_non_si_entra(app, aggiorna, crea_capo, avvisa, segreto):
    crea_capo()
    aggiorna(app)
    assert avvisa(evento(Iscritto.objects.first().identificativo), segreto=segreto) == 403
    assert not Escluso.objects.exists()


@pytest.mark.parametrize("configurato", ["", "corto"])
def test_avvisi_spenti_se_il_segreto_manca_o_e_corto(avvisa, configura, configurato):
    configura(onesignal_segreto=configurato)
    assert avvisa({}, segreto=f"Bearer {configurato}") == 403


def test_corpi_strani(avvisa, app):
    assert avvisa(b"{" + b" " * 20_000 + b"}") == 413
    assert avvisa(b"non json") == 400
    assert avvisa(b"[1]") == 400
    assert avvisa(b"\xff\xfe") == 400
    assert avvisa({}, app_id=uuid.uuid4()) == 404
    for chi in ("", "non-uuid", uuid.uuid4()):
        assert avvisa(evento(chi)) == 204
    assert avvisa(evento(uuid.uuid4(), "message.email.opened")) == 204
    assert not Escluso.objects.exists()


def test_l_avviso_vale_solo_per_la_sua_app(app, crea_app, aggiorna, crea_capo, avvisa):
    crea_capo(email="basta@example.org")
    aggiorna(app)
    chi = Iscritto.objects.get(email="basta@example.org").identificativo
    altra = crea_app(nome="Altra")
    assert avvisa(evento(chi), app_id=altra.app_id) == 204
    assert not Escluso.objects.exists()


def test_solo_post(avvisa, client, app):
    assert client.get(url("eventi", app.app_id)).status_code == 405


def test_impronta_non_dipende_dalla_chiave_di_django(settings):
    from timone.newsletter.iscritti import impronta

    prima = impronta("a.b+x@gmail.com")
    settings.SECRET_KEY = "un-altra"
    assert impronta("ab@gmail.com") == prima and prima[:2] + "@" != "ab"


def test_numeri_contano_i_disiscritti_una_volta(app, aggiorna, crea_capo, segretaria, onesignal):
    crea_capo(email="casa@example.org")
    crea_capo(email="casa@example.org")
    onesignal.aggiungi("casa@example.org", disiscritta=True)
    aggiorna(app)
    assert dict(services.numeri(app, segretaria))["Disiscritti"] == "1"
