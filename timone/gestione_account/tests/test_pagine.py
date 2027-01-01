import logging
import time

import httpx
import pytest
from allauth.socialaccount.models import SocialAccount
from django.contrib.messages import get_messages
from django.contrib.sessions.models import Session
from django.core.cache import cache
from django.urls import reverse

from timone.accounts.models import Ruolo, User
from timone.core.models import Storico

pytestmark = pytest.mark.django_db
PAGINE = (
    "/account/",
    "/account/entra/",
    "/account/ritorno/",
    "/account/1/",
    "/account/1/ruoli/tana/",
)


def html(risposta):
    return " ".join(risposta.content.decode().split())


def avvisi(risposta):
    return " ".join(str(m) for m in get_messages(risposta.wsgi_request))


# --- Chi può entrare ----------------------------------------------------------------------


@pytest.mark.parametrize("ruoli", [(), ("SEGRETERIA",), ("ADMIN",)])
def test_nessun_ruolo_di_timone_basta(finti, crea_utente, entra, ruoli):
    client = entra(crea_utente(*ruoli))
    assert {client.get(p).status_code for p in PAGINE} == {403}
    assert "Account e piattaforme" not in html(client.get("/"))
    assert not finti.richieste


def test_superutente_escluso(finti, superutente_con_totp, client):
    from timone.accounts.permessi import gestisce_account

    SocialAccount.objects.create(
        user=superutente_con_totp,
        provider="sestante",
        uid="uid-e",
        extra_data={"userinfo": {"groups": ["gestione-utenti"]}},
    )
    assert not gestisce_account(superutente_con_totp)


def test_anonimo_va_all_accesso(finti, client):
    assert client.get("/account/").headers["Location"].startswith("/accounts/login/")


def test_senza_configurazione_la_pagina_non_esiste(finti, settings, operatore, entra):
    settings.SESTANTE_ACCOUNT_CLIENT_SECRET = ""
    client = entra(operatore)
    assert {client.get(p).status_code for p in PAGINE} == {404}
    assert "Account e piattaforme" not in html(client.get("/"))


def test_escluso_chi_impersona_un_operatore(finti, operatore, crea_utente, entra):
    client = entra(crea_utente("ADMIN"))
    client.post(reverse("accounts:impersona"), {"user_pk": operatore.pk})
    assert client.session.get("hijack_history")
    assert {client.get(p).status_code for p in PAGINE} == {403}


def test_impersonare_chiude_la_sessione_con_sestante(finti, operatore, crea_utente, collegato):
    Ruolo.objects.create(utente=operatore, tipo="SEGRETERIA", origine="SESTANTE")
    collegato.post(reverse("accounts:impersona"), {"user_pk": crea_utente().pk})
    assert "account_sestante" not in collegato.session
    assert finti.modulo("/application/o/revoke/")["token"] == "gettone-operatore"


# --- Ingresso da Sestante -----------------------------------------------------------------


def test_andata_con_pkce_e_senza_rinnovo(finti, operatore, entra):
    indirizzo = httpx.URL(entra(operatore).get("/account/entra/").headers["Location"])
    p = indirizzo.params
    assert indirizzo.host == "sso.example.org"
    assert p["scope"] == "openid goauthentik.io/api"  # niente offline_access
    assert p["code_challenge_method"] == "S256" and len(p["code_challenge"]) == 43
    assert p["redirect_uri"] == "http://testserver/account/ritorno/"


def test_il_token_resta_cifrato_nella_sessione(finti, collegato):
    dati = collegato.session["account_sestante"]
    assert "gettone-operatore" not in str(dati)
    assert all("gettone-operatore" not in str(s.get_decoded()) for s in Session.objects.all())
    assert dati["fine"] <= time.time() + 15 * 60


def test_durata_mai_oltre_quindici_minuti(finti, operatore, entra):
    finti.durata = 86400
    client = entra(operatore)
    stato = client.get("/account/entra/").headers["Location"].split("state=")[1].split("&")[0]
    client.get("/account/ritorno/", {"code": "c", "state": stato})
    assert client.session["account_sestante"]["fine"] <= time.time() + 15 * 60


def test_stato_diverso_rifiutato(finti, operatore, entra):
    client = entra(operatore)
    client.get("/account/entra/")
    risposta = client.get("/account/ritorno/", {"code": "c", "state": "altro"})
    assert "non è riuscito" in avvisi(risposta)
    assert not finti.richieste and "account_sestante" not in client.session


def test_il_ritorno_vale_una_volta(finti, collegato):
    prima = len(finti.richieste)
    collegato.get("/account/ritorno/", {"code": "c-1", "state": "x"})
    assert len(finti.richieste) == prima


@pytest.mark.parametrize(
    "io",
    [
        {"uid": "uid-di-un-altro", "groups": [{"name": "gestione-utenti"}]},
        {"uid": "uid-operatore", "groups": [{"name": "segreteria"}]},
    ],
)
def test_altra_persona_o_fuori_dal_gruppo(finti, operatore, entra, io):
    finti.io = io
    client = entra(operatore)
    stato = client.get("/account/entra/").headers["Location"].split("state=")[1].split("&")[0]
    risposta = client.get("/account/ritorno/", {"code": "c", "state": stato})
    assert "altro account" in avvisi(risposta)
    assert "account_sestante" not in client.session
    assert finti.modulo("/application/o/revoke/")["token"] == "gettone-operatore"


def test_uscendo_il_token_si_revoca(finti, collegato):
    collegato.post("/accounts/logout/")
    assert finti.modulo("/application/o/revoke/")["token"] == "gettone-operatore"


def test_sessione_scaduta(finti, collegato):
    sessione = collegato.session
    sessione["account_sestante"] = {**sessione["account_sestante"], "fine": time.time() - 1}
    sessione.save()
    assert "scaduta" in html(collegato.post("/account/", {"q": "anna"}))
    assert "scaduta" in html(collegato.get("/account/1/ruoli/tana/"))


@pytest.mark.parametrize("stato", [401, 403])
def test_token_rifiutato_da_sestante(finti, collegato, stato):
    finti.stato_api = stato
    assert "scaduta" in html(collegato.get("/account/1/"))
    assert "account_sestante" not in collegato.session


# --- Elenco e scheda ----------------------------------------------------------------------


def test_elenco(finti, collegato):
    finti.richieste.clear()
    assert "Anna Rossi" not in html(collegato.get("/account/"))
    assert not finti.richieste  # si parte dalla ricerca
    pagina = html(collegato.post("/account/", {"q": "", "stato": ""}))
    assert "2 account" in pagina and "Anna Rossi" in pagina and "Tutte le piattaforme" in pagina
    assert "Disattivato" in pagina and "FOTO" not in pagina
    parametri = finti.richieste[-1].url.params
    assert parametri.get_list("type") == ["internal", "external"]
    collegato.post("/account/", {"q": "anna", "stato": "attivi", "pagina": "3"})
    parametri = finti.richieste[-1].url.params
    assert (parametri["is_active"], parametri["page"]) == ("true", "3")


def test_sestante_non_risponde(finti, collegato):
    finti.stato_api = 502
    for pagina in (collegato.post("/account/", {"q": "a"}), collegato.get("/account/1/")):
        assert pagina.status_code == 200 and "Sestante non risponde" in html(pagina)
    assert "Non disponibile" in html(collegato.get("/account/1/ruoli/tana/"))


def test_scheda(finti, collegato, crea_utente, crea_capo):
    utente = crea_utente("REDAZIONE_NEWSLETTER", capo=crea_capo(nome="Anna", cognome="Rossi"))
    SocialAccount.objects.create(user=utente, provider="sestante", uid="uid-1")
    finti.account[1]["groups_obj"] = [{"name": "segreteria"}, {"name": "interno"}]
    risposta = collegato.get("/account/1/")
    pagina = html(risposta)
    assert "Segreteria regionale" in pagina and "interno" not in pagina
    assert "Redazione della newsletter" in pagina and "Anna Rossi" in pagina
    assert pagina.count('hx-trigger="load"') == 2
    assert not finti.verso("tana.example.org")  # ogni riquadro si carica da solo
    assert "no-store" in risposta.headers["Cache-Control"]


def test_scheda_di_un_disattivato_e_di_un_limitato(finti, collegato):
    assert html(collegato.get("/account/2/")).count("Non può entrare") == 3
    finti.account[2]["is_active"] = True
    pagina = html(collegato.get("/account/2/"))
    assert pagina.count("Non può entrare") == 2 and pagina.count(">Può entrare<") == 1


def test_account_inesistenti_o_di_servizio(finti, collegato):
    finti.account[3] = {**finti.account[1], "pk": 3, "type": "service_account"}
    assert collegato.get("/account/3/").status_code == 404
    assert collegato.get("/account/99/").status_code == 404
    assert collegato.get("/account/99/ruoli/tana/").status_code == 404
    assert collegato.get("/account/1/ruoli/altra/").status_code == 404


def test_in_timone_trovata_per_email_ambigua_o_superutente(finti, collegato, crea_utente):
    utente = crea_utente()
    User.objects.filter(pk=utente.pk).update(email="Persona1@example.org")
    assert "Trovata per email" in html(collegato.get("/account/1/"))
    altro = SocialAccount.objects.create(user=utente, provider="sestante", uid="uid-altro")
    assert "Più account possibili" in html(collegato.get("/account/1/"))
    altro.delete()
    User.objects.filter(pk=utente.pk).update(is_superuser=True)
    assert "Nessun ruolo comunicato" in html(collegato.get("/account/1/"))


# --- Ruoli delle piattaforme --------------------------------------------------------------


def test_ruoli_di_una_piattaforma(finti, collegato):
    pagina = html(collegato.get("/account/1/ruoli/tana/"))
    assert "Responsabile della base</span>" in pagina and "Fino al 30/09/2027" in pagina
    (richiesta,) = finti.verso("tana.example.org")
    assert (richiesta.method, richiesta.url.path) == ("POST", "/api/integrazioni/v1/ruoli")
    assert richiesta.headers["Authorization"] == "Bearer " + "t" * 40
    assert not finti.verso("plancia.example.org")


def test_in_caso_di_errore_mai_nessun_ruolo(finti, collegato):
    finti.piattaforme["tana"] = lambda r: httpx.Response(503)
    pagina = html(collegato.get("/account/1/ruoli/tana/"))
    assert "Non disponibile" in pagina and "Riprova" in pagina and "essun ruolo" not in pagina
    assert "Responsabile" in html(collegato.get("/account/1/ruoli/plancia/"))


def test_niente_copie_dei_ruoli(finti, collegato, caplog, django_assert_num_queries):
    prima = Storico.objects.count()
    with caplog.at_level(logging.DEBUG):
        collegato.post("/account/", {"q": "persona1@example.org"})
        collegato.get("/account/1/")
        collegato.get("/account/1/ruoli/tana/")
        finti.piattaforme["tana"] = lambda r: httpx.Response(200, text="persona1@example.org")
        collegato.get("/account/1/ruoli/tana/")
    assert Storico.objects.count() == prima
    assert "RESPONSABILE" not in str(dict(collegato.session.items()))
    assert "Responsabile" not in str(getattr(cache, "_cache", ""))
    nostri = " ".join(r.getMessage() for r in caplog.records if r.name.startswith("timone"))
    assert "tana non disponibili" in nostri
    for vietato in ("persona1", "uid-1", "Responsabile", "gettone", "t" * 40):
        assert vietato not in nostri
