"""Inviti su Sestante e richieste di accesso. Sestante è simulato: nessuna chiamata reale."""

import datetime
import json
import logging

import httpx
import pytest
from allauth.socialaccount.models import SocialAccount
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils import timezone

from timone.accounts import inviti, richieste
from timone.accounts.models import InvitoSestante, RichiestaAccesso, User

pytestmark = pytest.mark.django_db
SEGRETO = "segreto-del-servizio-di-prova"
UUID = "0a1b2c3d-1111-4222-8333-444455556666"


@pytest.fixture(autouse=True)
def _cache_pulita():
    cache.clear()


class Sestante:
    """Risponde come le API di Authentik usate dal contratto SSO § 10."""

    def __init__(self) -> None:
        self.richieste: list[httpx.Request] = []
        self.errore: int | None = None
        self.irraggiungibile = False
        self.creati = 0

    def __call__(self, richiesta: httpx.Request) -> httpx.Response:
        self.richieste.append(richiesta)
        if self.irraggiungibile:
            raise httpx.ConnectError(f"no route {richiesta.url}")
        if self.errore:
            # Il servizio ripete nella risposta dati che non devono finire nei log
            corpo = {"detail": f"{SEGRETO} {UUID} persona@example.org"}
            return httpx.Response(self.errore, json=corpo)
        if richiesta.method == "GET":
            return httpx.Response(200, json={"pk": "flusso-1"})
        if richiesta.method == "DELETE":
            return httpx.Response(204)
        self.creati += 1
        return httpx.Response(201, json={"pk": f"{UUID[:-1]}{self.creati}"})

    def metodi(self) -> list[str]:
        return [r.method for r in self.richieste]


@pytest.fixture
def sestante(settings, monkeypatch):
    settings.SESTANTE_INVITI_TOKEN = SEGRETO
    finto = Sestante()
    originale = httpx.Client
    monkeypatch.setattr(
        inviti.httpx,
        "Client",
        lambda **opzioni: originale(transport=httpx.MockTransport(finto), **opzioni),
    )
    return finto


@pytest.fixture
def al_commit(django_capture_on_commit_callbacks):
    return lambda: django_capture_on_commit_callbacks(execute=True)


def test_invito_come_da_contratto(sestante, al_commit, crea_capo, crea_utente, mailoutbox):
    capo, segreteria = crea_capo(), crea_utente("SEGRETERIA")
    with al_commit():
        accesso = inviti.assicura_accesso(capo, capo.email.upper(), richiesto_da=segreteria)
        assert sestante.richieste == []  # solo dopo la conferma della transazione
    assert accesso.nuovo and accesso.utente.email == capo.email
    lettura, creazione = sestante.richieste
    assert str(lettura.url).endswith("/api/v3/flows/instances/sestante-iscrizione-invito/")
    assert creazione.headers["Authorization"] == f"Bearer {SEGRETO}"
    dati = json.loads(creazione.content)
    assert dati["name"].startswith("timone-")
    assert (dati["flow"], dati["single_use"]) == ("flusso-1", False)
    assert dati["fixed_data"] == {
        "email": capo.email,
        "username": capo.email,
        "name": capo.nome_completo,
        "attributes.invito": {"piattaforma": "timone", "richiesto_da": segreteria.email},
    }
    durata = datetime.datetime.fromisoformat(dati["expires"]) - timezone.now()
    assert datetime.timedelta(days=6, hours=23) < durata <= datetime.timedelta(days=7)
    (messaggio,) = mailoutbox
    assert messaggio.to == [capo.email]
    link = f"/if/flow/sestante-iscrizione-invito/?itoken={UUID[:-1]}1"
    assert link in messaggio.body and link in messaggio.alternatives[0].content
    invito = InvitoSestante.objects.get()
    assert invito.stato == "INVIATO"


def test_chi_ha_gia_un_account_non_viene_toccato(sestante, al_commit, crea_utente):
    utente = crea_utente()
    with al_commit():
        accesso = inviti.assicura_accesso(utente.capo, "altra@example.org", richiesto_da=utente)
    assert (accesso.utente, accesso.nuovo) == (utente, False)
    assert sestante.richieste == []
    utente_prima = utente.email
    utente.refresh_from_db()
    assert utente.email == utente_prima


def test_email_di_un_altro_capo_rifiutata(crea_utente, crea_capo):
    altro = crea_utente()
    with pytest.raises(inviti.EmailGiaUsata):
        inviti.assicura_accesso(crea_capo(), altro.email.upper(), richiesto_da=altro)


@pytest.mark.parametrize("guasto", ["errore", "irraggiungibile"])
def test_errore_senza_nuovi_tentativi_e_senza_segreti_nei_log(
    sestante, al_commit, crea_capo, crea_utente, mailoutbox, caplog, guasto
):
    caplog.set_level(logging.DEBUG)
    setattr(sestante, guasto, 500 if guasto == "errore" else True)
    segreteria, capo = crea_utente("SEGRETERIA"), crea_capo()
    with al_commit():
        inviti.assicura_accesso(capo, capo.email, richiesto_da=segreteria)
    assert len(sestante.richieste) == 1
    invito = InvitoSestante.objects.get()
    assert (invito.stato, bool(invito.errore)) == ("ERRORE", True)
    assert [m.to for m in mailoutbox] == [[segreteria.email]]  # avvisata la segreteria
    testo = "\n".join(r.getMessage() for r in caplog.records if r.name.startswith("timone"))
    assert "Sestante" in testo
    if guasto == "errore":
        assert "500" in testo
    for segreto in (SEGRETO, UUID, "persona@example.org", capo.email):
        assert segreto not in testo
    assert User.objects.filter(capo=capo).exists()  # l'operazione resta valida


def test_senza_token_funziona_e_avvisa(al_commit, crea_capo, crea_utente, mailoutbox):
    segreteria, capo = crea_utente("SEGRETERIA"), crea_capo()
    with al_commit():
        inviti.assicura_accesso(capo, capo.email, richiesto_da=segreteria)
    assert InvitoSestante.objects.get().stato == "SENZA_TOKEN"
    assert [m.to for m in mailoutbox] == [[segreteria.email]]


def test_revoca_e_nuovo_invito(sestante, al_commit, crea_capo, crea_utente, caplog):
    caplog.set_level(logging.DEBUG)
    segreteria, capo = crea_utente("SEGRETERIA"), crea_capo()
    with al_commit():
        utente = inviti.assicura_accesso(capo, capo.email, richiesto_da=segreteria).utente
    with pytest.raises(ValidationError):  # doppio clic
        inviti.rimanda(utente, richiesto_da=segreteria)
    with al_commit():
        inviti.revoca(utente, revocato_da=segreteria)
    assert sestante.metodi() == ["GET", "POST", "DELETE"]
    assert str(sestante.richieste[-1].url).endswith(f"/invitations/{UUID[:-1]}1/")
    assert UUID[:-1] not in "\n".join(
        r.getMessage() for r in caplog.records if r.levelno > logging.DEBUG
    )
    with al_commit():
        inviti.rimanda(utente, richiesto_da=segreteria)
    assert sestante.creati == 2


def test_rimandare_usa_lo_stesso_link_finche_vale(
    sestante, al_commit, crea_capo, crea_utente, mailoutbox
):
    segreteria, capo = crea_utente("SEGRETERIA"), crea_capo()
    with al_commit():
        utente = inviti.assicura_accesso(capo, capo.email, richiesto_da=segreteria).utente
    InvitoSestante.objects.update(inviato_il=timezone.now() - datetime.timedelta(hours=1))
    with al_commit():
        inviti.rimanda(utente, richiesto_da=segreteria)
    assert (sestante.creati, len(mailoutbox)) == (1, 2)
    InvitoSestante.objects.update(
        inviato_il=timezone.now() - datetime.timedelta(days=8), scade_il=timezone.now()
    )
    with al_commit():
        inviti.rimanda(utente, richiesto_da=segreteria)
    assert sestante.creati == 2


def test_chi_e_gia_entrato_non_si_invita(crea_utente):
    utente = crea_utente()
    SocialAccount.objects.create(user=utente, provider="sestante", uid="x")
    with pytest.raises(ValidationError):
        inviti.rimanda(utente, richiesto_da=crea_utente("SEGRETERIA"))


def test_invita_delegato(sestante, al_commit, crea_capo, crea_utente):
    capocampo, capo = crea_utente(), crea_capo()
    with al_commit():
        accesso = inviti.invita_delegato(capo, capocampo)
    assert accesso is not None and accesso.utente.email == capo.email
    # Email già usata: coda della segreteria, una volta sola
    altro = crea_capo(email=capocampo.email)
    assert inviti.invita_delegato(altro, capocampo) is None
    assert inviti.invita_delegato(altro, capocampo) is None
    assert RichiestaAccesso.objects.filter(tipo="DELEGA", capo=altro).count() == 1


# --- Richieste di accesso -----------------------------------------------------------------

PAGINA = "/richiesta-accesso/"


def test_risposta_identica(client, crea_capo, crea_utente, django_assert_num_queries):
    """Capo vero, email sbagliata, codice inesistente, capo con account: stessa risposta e stesso
    numero di query, quindi stesso lavoro."""
    vero, con_account = crea_capo(), crea_utente().capo
    casi = [
        (vero.codice_socio, vero.email),
        (vero.codice_socio, "sbagliata@example.org"),
        ("1", "nessuno@example.org"),
        (con_account.codice_socio, con_account.email),
    ]
    risposte, query = [], []
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    for codice, email in casi:
        cache.clear()
        with CaptureQueriesContext(
            connection,
        ) as eseguite:
            r = client.post(PAGINA, {"codice_socio": codice, "email_buonastrada": email})
        risposte.append((r.status_code, r.content, sorted(r.headers)))
        query.append([q["sql"].split()[0:3] for q in eseguite])
    assert all(r == risposte[0] for r in risposte)
    assert all(q == query[0] for q in query)
    assert richieste.verifica_ricevute() == 2
    assert set(RichiestaAccesso.objects.values_list("capo", flat=True)) == {
        vero.pk,
        con_account.pk,
    }


def test_limite_per_indirizzo(client):
    dati = {"codice_socio": "1", "email_buonastrada": "a@example.org"}
    stati = [client.post(PAGINA, dati).status_code for _ in range(6)]
    assert stati == [200] * 5 + [429]
    assert client.post(PAGINA, dati, REMOTE_ADDR="203.0.113.9").status_code == 200


def test_richieste_chiuse(client):
    from timone.core.models import Impostazioni

    Impostazioni.objects.create(pk=1, richieste_accesso_aperte=False)
    client.post(PAGINA, {"codice_socio": "1", "email_buonastrada": "a@example.org"})
    assert not RichiestaAccesso.objects.exists()


def _richiesta(capo, email="") -> RichiestaAccesso:
    richieste.ricevi(capo.codice_socio, capo.email, email)
    richieste.verifica_ricevute()
    return RichiestaAccesso.objects.get(capo=capo)


def test_doppia_richiesta_una_sola_in_coda(crea_capo):
    capo = crea_capo()
    _richiesta(capo)
    _richiesta(capo)


def test_approva_dalla_coda(entra, crea_utente, crea_capo):
    altro, capo = crea_utente(), crea_capo()
    richiesta = _richiesta(capo, altro.email)
    controllo = richieste.controlla(richiesta)
    assert controllo.email_usata and controllo.email_diversa
    client, pagina = entra(crea_utente("SEGRETERIA")), reverse("accounts:richieste")
    assert "già di un altro account" in client.get(pagina).content.decode()
    client.post(pagina, {"richiesta": richiesta.pk, "azione": "approva", "email": altro.email})
    richiesta.refresh_from_db()
    assert richiesta.stato == "APERTA"  # bloccata finché l'email non cambia
    client.post(pagina, {"richiesta": richiesta.pk, "azione": "approva", "email": capo.email})
    richiesta.refresh_from_db()
    assert (richiesta.stato, richiesta.utente.capo) == ("APPROVATA", capo)
    client.post(pagina, {"richiesta": richiesta.pk, "azione": "annulla"})
    assert not User.objects.filter(capo=capo).exists()
    assert InvitoSestante.objects.get().stato == "REVOCATO"


def test_rifiuto_scritto_all_email_di_buonastrada(al_commit, crea_utente, crea_capo, mailoutbox):
    capo, segreteria = crea_capo(), crea_utente("SEGRETERIA")
    richiesta = _richiesta(capo, "sconosciuto@example.org")
    with pytest.raises(ValidationError):
        richieste.rifiuta(richiesta, "  ", da=segreteria)
    with al_commit():
        richieste.rifiuta(richiesta, "Email non tua", da=segreteria)
    (messaggio,) = mailoutbox
    assert messaggio.to == [capo.email]
    assert "Email non tua" in messaggio.body


def test_collegamento_dopo_il_primo_accesso(entra, crea_capo, crea_utente):
    anna = User.objects.create_user("anna@example.org")
    capo, segreteria = crea_capo(), crea_utente("SEGRETERIA")
    client, pagina = entra(anna), reverse("accounts:collegamento")
    risposte = {
        client.post(pagina, {"codice_socio": codice}).headers["Location"]
        for codice in ("1", capo.codice_socio)
    }
    assert risposte == {"/"}
    richiesta = RichiestaAccesso.objects.get()  # la seconda sostituisce la prima
    anna.refresh_from_db()
    assert anna.capo is None
    richieste.approva(richiesta, da=segreteria)
    anna.refresh_from_db()
    assert anna.capo == capo


def test_correggere_l_email_prima_del_primo_accesso(
    sestante, al_commit, entra, crea_utente, crea_capo
):
    segreteria, capo = crea_utente("SEGRETERIA"), crea_capo()
    with al_commit():
        utente = inviti.assicura_accesso(capo, capo.email, richiesto_da=segreteria).utente
    pagina = reverse("accounts:utente", args=[utente.pk])
    with al_commit():
        entra(segreteria).post(pagina, {"azione": "email", "email": "giusta@example.org"})
    utente.refresh_from_db()
    assert utente.email == "giusta@example.org"
    assert "DELETE" in sestante.metodi() and sestante.creati == 2
    contenuto = entra(segreteria).get(pagina).content.decode()
    assert UUID[:-1] not in contenuto  # il link non si mostra nemmeno alla segreteria


def test_revocato_mentre_sestante_risponde(
    sestante, al_commit, crea_capo, crea_utente, monkeypatch
):
    """L'invito nato nel frattempo si elimina e il suo link non si riusa."""
    segreteria, capo = crea_utente("SEGRETERIA"), crea_capo()
    crea = inviti._crea_su_sestante

    def crea_e_revoca(invito):
        esito = crea(invito)
        inviti.revoca(invito.utente, revocato_da=segreteria)
        return esito

    monkeypatch.setattr(inviti, "_crea_su_sestante", crea_e_revoca)
    with al_commit():
        inviti.assicura_accesso(capo, capo.email, richiesto_da=segreteria)
    invito = InvitoSestante.objects.get()
    assert (invito.stato, invito.token) == ("REVOCATO", "")
    assert sestante.metodi()[-1] == "DELETE"


def test_posta_guasta_senza_indirizzi_nei_log(al_commit, crea_utente, monkeypatch, caplog):
    from timone.accounts import profilo
    from timone.core import posta

    def rotta(*args, **kwargs):
        raise OSError("550 avvisi@example.org rifiutato")

    monkeypatch.setattr(posta, "invia", rotta)
    with al_commit():
        profilo.cambia_email_avvisi(crea_utente(), "avvisi@example.org")
    assert "conferma_email_avvisi" in caplog.text and "avvisi@example.org" not in caplog.text
