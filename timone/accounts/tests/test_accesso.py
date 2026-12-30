"""Accesso di emergenza: solo il superutente, TOTP obbligatorio, nessuna registrazione."""

import pytest
from allauth.mfa.models import Authenticator
from allauth.mfa.totp.internal import auth as totp
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.test import Client
from django.urls import NoReverseMatch, reverse

from timone.accounts.middleware import TOTP_ATTIVATO_QUI
from timone.accounts.models import User
from timone.core.models import Manutenzione

PASSWORD = "una-password-di-prova-lunga"
EMERGENZA = "/accesso-emergenza/"
TOTP = "/accounts/2fa/totp/activate/"


@pytest.fixture(autouse=True)
def _cache_pulita():
    cache.clear()  # limiti sui tentativi di allauth


@pytest.fixture
def superutente(db) -> User:
    return User.objects.create_superuser("Emergenza@Example.org", PASSWORD)


def _entra(client, email="emergenza@example.org", password=PASSWORD, **extra):
    return client.post(EMERGENZA, {"login": email, "password": password}, **extra)


def _codice(segreto: str) -> str:
    return totp.format_hotp_value(
        totp.hotp_value(segreto, next(iter(totp.yield_hotp_counters_from_time())))
    )


def _con_totp(utente: User) -> str:
    segreto = totp.generate_totp_secret()
    totp.TOTP.activate(utente, segreto)
    return segreto


@pytest.mark.django_db(transaction=True)  # il segnale di allauth parte al commit
def test_primo_accesso_obbliga_ad_attivare_il_totp(transactional_db, client, superutente):
    _entra(client)
    for pagina in ("/", "/django-admin/", "/accounts/2fa/", "/accounts/2fa/recovery-codes/"):
        risposta = client.get(pagina)
        assert (risposta.status_code, risposta.headers["Location"]) == (302, TOTP), pagina
    # allauth chiede di nuovo la password prima di mostrare la chiave, poi si arriva ai codici
    conferma = client.get(TOTP).headers["Location"]
    assert conferma.startswith("/accounts/reauthenticate/")
    assert client.post(conferma, {"password": PASSWORD}).headers["Location"] == TOTP
    pagina = client.get(TOTP)
    assert pagina.status_code == 200
    vecchia = Client()  # entrata con la sola password prima dell'attivazione
    _entra(vecchia)
    risposta = client.post(TOTP, {"code": _codice(pagina.context["form"].secret)})
    assert risposta.headers["Location"] == reverse("mfa_view_recovery_codes")
    assert client.get("/django-admin/").status_code == 200
    # La sessione aperta con la sola password non vale più
    assert vecchia.get("/django-admin/").headers["Location"] == "/accounts/login/"
    assert "_auth_user_id" not in vecchia.session


def test_con_totp_la_password_non_basta(client, superutente):
    segreto = _con_totp(superutente)
    risposta = _entra(client)
    assert risposta.headers["Location"].startswith(reverse("mfa_authenticate"))
    assert client.get("/django-admin/").status_code == 302  # non ancora entrato
    client.post(reverse("mfa_authenticate"), {"code": _codice(segreto)})
    assert client.get("/django-admin/").status_code == 200


def test_l_admin_non_ha_un_accesso_proprio(client, superutente):
    _con_totp(superutente)
    risposta = client.post(
        "/django-admin/login/", {"username": superutente.email, "password": PASSWORD}
    )
    assert risposta.status_code == 302
    assert risposta.headers["Location"].startswith("/accounts/login/")
    assert "_auth_user_id" not in client.session


def test_utente_normale_con_password_rifiutato(client, db):
    User.objects.create_user("capo@example.org", PASSWORD)
    risposta = _entra(client, "capo@example.org")
    assert risposta.status_code == 200
    assert "_auth_user_id" not in client.session


def test_superutente_disattivato_rifiutato(client, superutente):
    superutente.is_active = False
    superutente.save()
    _entra(client)
    assert "_auth_user_id" not in client.session


def test_pagina_di_emergenza_non_collegata(client, db):
    for pagina in ("/", "/accounts/login/"):
        assert "emergenza" not in client.get(pagina).content.decode().lower()


@pytest.mark.parametrize(
    "nome", ["account_signup", "account_reset_password", "account_change_password", "account_email"]
)
def test_nessuna_registrazione_ne_recupero_password(nome):
    with pytest.raises(NoReverseMatch):
        reverse(nome)


def test_blocco_dopo_troppi_tentativi(client, superutente, settings):
    settings.AXES_FAILURE_LIMIT = 3
    for _ in range(3):
        risposta = _entra(client, password="sbagliata")
    assert risposta.status_code == 429
    assert "Troppi tentativi" in risposta.content.decode()
    # Anche con la password giusta, e con altre maiuscole nell'email
    assert _entra(client, "EMERGENZA@example.org").status_code == 429
    # Da un altro indirizzo l'accesso di emergenza resta possibile
    assert _entra(client, REMOTE_ADDR="203.0.113.9").status_code == 302


def test_un_solo_superutente(superutente):
    with pytest.raises(IntegrityError), transaction.atomic():
        User.objects.create_superuser("altro@example.org", PASSWORD)
    User.objects.create_user("a@example.org")
    User.objects.create_user("b@example.org")


def test_email_unica_senza_distinguere_le_maiuscole(superutente):
    assert superutente.email == "emergenza@example.org"
    with pytest.raises(IntegrityError), transaction.atomic():
        User(email="EMERGENZA@example.org").save()


def test_utente_senza_password_non_ha_password_utilizzabile(db):
    assert not User.objects.create_user("capo@example.org").has_usable_password()


def test_disattivare_il_totp_lo_richiede_di_nuovo(client, superutente):
    _con_totp(superutente)
    client.force_login(superutente, backend="timone.accounts.backends.EmergenzaBackend")
    sessione = client.session
    sessione[TOTP_ATTIVATO_QUI] = True
    sessione.save()
    assert client.get("/").status_code == 200
    Authenticator.objects.all().delete()
    assert client.get("/").headers["Location"] == TOTP


def test_gli_errori_di_altri_non_chiudono_fuori_il_superutente(client, superutente):
    """Con i limiti reali di allauth e axes: conoscere l'email non basta per bloccare l'accesso."""
    for n in range(12):
        _entra(client, password="sbagliata", REMOTE_ADDR=f"198.51.100.{n}")
    assert _entra(client, REMOTE_ADDR="203.0.113.9").status_code == 302


def test_limite_di_allauth_sullo_stesso_indirizzo(client, superutente):
    for _ in range(5):
        _entra(client, password="sbagliata")
    assert _entra(client).status_code == 200  # password giusta, ma troppi tentativi
    assert "_auth_user_id" not in client.session


def test_pagina_troppi_tentativi_di_allauth(client, superutente):
    for _ in range(40):
        risposta = client.post(EMERGENZA, {"login": "", "password": ""})
        if risposta.status_code == 429:
            break
    assert risposta.status_code == 429
    assert "style-src 'unsafe-inline'" in risposta.headers["Content-Security-Policy"]


def test_in_manutenzione_il_superutente_puo_entrare(client, superutente):
    segreto = _con_totp(superutente)
    Manutenzione.objects.create(pk=1, attiva=True)
    assert client.get("/accounts/login/").status_code == 503
    assert client.get(EMERGENZA).status_code == 200
    _entra(client)
    client.post(reverse("mfa_authenticate"), {"code": _codice(segreto)})
    assert client.get("/django-admin/").status_code == 200


def test_il_superutente_non_si_elimina_ne_si_disattiva_dall_admin(client, superutente):
    segreto = _con_totp(superutente)
    _entra(client)
    client.post(reverse("mfa_authenticate"), {"code": _codice(segreto)})
    scheda = f"/django-admin/accounts/user/{superutente.pk}/"
    assert client.get(f"{scheda}delete/").status_code == 403
    assert client.post(f"{scheda}change/", {"first_name": "Prova"}).status_code == 302
    superutente.refresh_from_db()
    assert (superutente.first_name, superutente.is_active) == ("Prova", True)
