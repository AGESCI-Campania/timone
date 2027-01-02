"""Accesso con Sestante: collegamento, rifiuti, ruoli globali, foto. Nessuna chiamata reale."""

import base64
import io

import pytest
from allauth.account.models import EmailAddress
from allauth.core import context
from allauth.socialaccount.internal.flows.login import complete_login
from allauth.socialaccount.models import SocialAccount
from django.contrib.messages import get_messages
from django.contrib.messages.storage.fallback import FallbackStorage
from django.contrib.sessions.backends.db import SessionStore
from django.test import RequestFactory
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from timone.accounts.adapters import (
    TimoneMFAAdapter,
    TimoneSocialAccountAdapter,
    lettura_gruppi,
)
from timone.accounts.models import Ruolo, User
from timone.anagrafica.models import Incarico, TipoIncarico
from timone.core.models import Storico

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def sestante(settings):
    settings.SOCIALACCOUNT_PROVIDERS = {
        "openid_connect": {
            "OAUTH_PKCE_ENABLED": True,
            "APPS": [
                {
                    "provider_id": "sestante",
                    "name": "SSO AGESCI Campania",
                    "client_id": "prova",
                    "secret": "prova",
                    "settings": {
                        "server_url": "https://sso.example.org/application/o/timone",
                        "scope": ["openid", "profile", "email", "avatar"],
                    },
                }
            ],
        }
    }


def accedi(email, *, uid="sub-1", gruppi=(), process="login", richiesta=None, **claims):
    """Come il ritorno da Sestante, dopo lo scambio dei token. -> (richiesta, risposta)."""
    from django.contrib.auth.models import AnonymousUser

    if richiesta is None:
        richiesta = RequestFactory().get("/accounts/oidc/sestante/login/callback/")
        richiesta.session = SessionStore()
        richiesta.user = AnonymousUser()
        richiesta._messages = FallbackStorage(richiesta)
    userinfo = {"sub": uid, "email": email, "name": "Anna Rossi", "groups": list(gruppi), **claims}
    with context.request_context(richiesta):
        provider = TimoneSocialAccountAdapter(richiesta).get_provider(richiesta, "sestante")
        login = provider.sociallogin_from_response(richiesta, {"userinfo": userinfo})
        login.state = {"process": process}
        risposta = complete_login(richiesta, login)
    return richiesta, risposta


def rifiutato(esito) -> str:
    richiesta, risposta = esito
    assert risposta.headers["Location"] == reverse("account_login")
    assert "_auth_user_id" not in richiesta.session
    return " ".join(str(m) for m in get_messages(richiesta))


def tipi(utente) -> set[str]:
    return set(utente.ruoli.attivi().values_list("tipo", flat=True))


def immagine(formato="PNG", lato=400) -> str:
    uscita = io.BytesIO()
    Image.new("RGB", (lato, lato), "red").save(uscita, formato)
    return f"data:image/{formato.lower()};base64," + base64.b64encode(uscita.getvalue()).decode()


def test_primo_accesso_crea_l_utente_senza_password():
    richiesta, risposta = accedi("Nuova@Example.org")
    utente = User.objects.get()
    assert risposta.headers["Location"] == "/"
    assert richiesta.session["_auth_user_id"] == str(utente.pk)
    assert richiesta.session["_auth_user_backend"].endswith("SestanteBackend")
    assert utente.email == "nuova@example.org"
    assert not utente.has_usable_password()
    assert not utente.is_superuser


@pytest.mark.parametrize("verificata", [True, False, None])
def test_collega_l_account_preregistrato_senza_distinguere_le_maiuscole(crea_utente, verificata):
    utente = crea_utente()
    accedi(utente.email.upper(), email_verified=verificata)
    assert SocialAccount.objects.get().user == utente
    assert User.objects.count() == 1


@pytest.mark.parametrize("email", ["", None])
def test_email_mancante_rifiutata(email):
    assert "non ha un'email" in rifiutato(accedi(email))
    assert not User.objects.exists()


def test_email_gia_di_un_altro_account_sestante_rifiutata():
    accedi("anna@example.org", uid="sub-1")
    assert "già usata" in rifiutato(accedi("anna@example.org", uid="sub-2"))
    assert SocialAccount.objects.count() == 1


def test_email_cambiata_su_sestante():
    accedi("anna@example.org")
    accedi("anna.nuova@example.org")
    utente = User.objects.get()
    assert utente.email == "anna.nuova@example.org"
    assert list(EmailAddress.objects.values_list("email", flat=True)) == [utente.email]
    User.objects.create_user("altra@example.org")
    assert "già usata" in rifiutato(accedi("altra@example.org"))


def test_il_superutente_non_entra_con_sestante():
    User.objects.create_superuser("emergenza@example.org", "password-di-prova")
    rifiutato(accedi("emergenza@example.org"))
    assert not SocialAccount.objects.exists()


def test_process_connect_rifiutato():
    rifiutato(accedi("anna@example.org", process="connect"))
    assert not User.objects.exists()


def test_utente_disattivato_non_entra():
    accedi("anna@example.org")
    User.objects.update(is_active=False)
    richiesta, _ = accedi("anna@example.org")
    assert "_auth_user_id" not in richiesta.session


def test_ruoli_globali_ricalcolati_a_ogni_accesso(crea_utente):
    utente = crea_utente("REDAZIONE_NEWSLETTER")
    accedi(utente.email, gruppi=["segreteria", "admin-multipiattaforma", "authentik Admins", 3])
    assert tipi(utente) == {"SEGRETERIA", "ADMIN", "REDAZIONE_NEWSLETTER"}
    accedi(utente.email, gruppi=["segreteria"])
    assert tipi(utente) == {"SEGRETERIA", "REDAZIONE_NEWSLETTER"}
    accedi(utente.email)
    assert tipi(utente) == {"REDAZIONE_NEWSLETTER"}  # quelli locali non si toccano
    assert Ruolo.objects.filter(origine="SESTANTE").count() == 2  # chiusi, non cancellati
    assert Storico.objects.filter(azione="ruolo.chiuso").count() == 2
    utente.refresh_from_db()
    assert not utente.is_superuser and not utente.is_staff


def test_collegamento_automatico_per_email(crea_capo):
    capo = crea_capo(email="anna@example.org")
    Incarico.objects.create(
        capo=capo,
        tipo=TipoIncarico.objects.get_or_create(
            codice="IRO", defaults={"nome": "IRO", "posti": "DIARCHIA"}
        )[0],
        dal="2020-01-01",
    )
    accedi("Anna@example.org")
    utente = User.objects.get()
    assert utente.capo == capo
    assert tipi(utente) == {"IRO"}


def test_niente_collegamento_se_l_email_e_di_due_capi(crea_capo):
    crea_capo(email="famiglia@example.org")
    crea_capo(email="famiglia@example.org")
    accedi("famiglia@example.org")
    assert User.objects.get().capo is None


def test_niente_collegamento_se_il_capo_ha_gia_un_account_o_non_e_attivo(crea_capo, crea_utente):
    crea_utente(capo=crea_capo(email="anna@example.org"))
    accedi("anna@example.org")
    crea_capo(email="luca@example.org", attivo=False)
    accedi("luca@example.org", uid="sub-2")
    assert not User.objects.filter(socialaccount__isnull=False, capo__isnull=False).exists()


def test_foto_ridotta_e_mai_salvata_nei_dati_dell_account():
    for _ in range(2):  # al secondo accesso allauth salva extra_data prima dell'adapter
        accedi("anna@example.org", picture=immagine())
        assert "picture" not in SocialAccount.objects.get().extra_data["userinfo"]
    utente = User.objects.get()
    with Image.open(utente.foto.open()) as foto:
        assert (foto.format, foto.size) == ("JPEG", (256, 256))
    accedi("anna@example.org")  # tolta su Sestante
    utente.refresh_from_db()
    assert not utente.foto


@pytest.mark.parametrize(
    "picture",
    [
        "data:image/svg+xml;base64,PHN2Zy8+",
        "data:image/png;base64,non-base64!",
        "data:image/png;base64," + base64.b64encode(b"<script>").decode(),
        "data:image/png;base64," + "A" * 800_000,
        "data:,",
        "https://www.gravatar.com/avatar/x",
    ],
)
def test_foto_non_valida_non_blocca_l_accesso(picture):
    richiesta, _ = accedi("anna@example.org", picture=picture)
    assert "_auth_user_id" in richiesta.session
    assert not User.objects.get().foto


def test_foto_visibile_solo_a_se_stessi_e_alla_segreteria(entra, crea_utente):
    accedi("anna@example.org", picture=immagine())
    anna = User.objects.get()
    pagina = reverse("accounts:foto", args=[anna.pk])
    assert entra(anna).get(pagina).status_code == 200
    assert entra(crea_utente("IRO")).get(pagina).status_code == 404
    assert entra(crea_utente("SEGRETERIA")).get(pagina).status_code == 200


def test_foto_in_produzione_la_manda_nginx(entra, settings):
    accedi("anna@example.org", picture=immagine())
    anna = User.objects.get()
    settings.DIETRO_PROXY = True
    risposta = entra(anna).get(reverse("accounts:foto", args=[anna.pk]))
    assert risposta.headers["X-Accel-Redirect"] == f"/protetti/{anna.foto.name}"


def test_secondo_fattore_solo_in_base_alla_sessione(superutente_con_totp):
    richiesta, _ = accedi("anna@example.org")
    anna = User.objects.get(email="anna@example.org")
    from allauth.mfa.totp.internal import auth as totp
    from django.contrib.auth.models import AnonymousUser

    totp.TOTP.activate(anna, totp.generate_totp_secret())
    richiesta.user = AnonymousUser()
    with context.request_context(richiesta):
        assert not TimoneMFAAdapter().is_mfa_enabled(anna)
        assert TimoneMFAAdapter().is_mfa_enabled(superutente_con_totp)
        richiesta.session["account_authentication_methods"] = [{"method": "password"}]
        assert TimoneMFAAdapter().is_mfa_enabled(anna)


def test_pagine_del_secondo_fattore_solo_per_il_superutente(entra, crea_utente):
    assert entra(crea_utente("ADMIN")).get("/accounts/2fa/").status_code == 404


def test_pulsante_solo_con_le_credenziali(client, settings):
    pagina = client.get("/accounts/login/?next=//cattivo.example").content.decode()
    assert "Accedi con SSO AGESCI Campania" in pagina
    assert "/accounts/oidc/sestante/login/?next=%2F" in pagina and "cattivo" not in pagina
    settings.SOCIALACCOUNT_PROVIDERS = {}
    assert "Accedi con SSO" not in client.get("/accounts/login/").content.decode()
    assert client.get("/accounts/oidc/sestante/login/").status_code == 404


def test_indirizzo_di_ritorno_del_contratto():
    indirizzo = reverse("openid_connect_callback", args=["sestante"])
    assert indirizzo == "/accounts/oidc/sestante/login/callback/"


def test_errore_di_sestante_torna_alla_pagina_di_accesso(client):
    risposta = client.get("/accounts/oidc/sestante/login/callback/?error=access_denied")
    assert risposta.headers["Location"] == "/accounts/login/"


def test_avvio_verso_sestante(client, monkeypatch):
    from urllib.parse import parse_qs, urlsplit

    from allauth.socialaccount.providers.openid_connect.views import OpenIDConnectOAuth2Adapter

    indirizzi = {
        "authorization_endpoint": "https://sso.example.org/application/o/authorize/",
        "token_endpoint": "https://sso.example.org/application/o/token/",
        "userinfo_endpoint": "https://sso.example.org/application/o/userinfo/",
    }
    monkeypatch.setattr(OpenIDConnectOAuth2Adapter, "openid_config", indirizzi)
    risposta = client.get("/accounts/oidc/sestante/login/?next=/profilo/")
    destinazione = urlsplit(risposta.headers["Location"])
    parametri = parse_qs(destinazione.query)
    assert risposta.status_code == 302 and destinazione.netloc == "sso.example.org"
    assert parametri["redirect_uri"][0].endswith("/accounts/oidc/sestante/login/callback/")
    assert parametri["code_challenge_method"] == ["S256"]
    assert set(parametri["scope"][0].split()) == {"openid", "profile", "email", "avatar"}


def test_ripassando_da_sestante_la_sessione_resta_e_si_rinnova():
    """«Conferma con SSO»: si è già entrati, e i gruppi si rileggono (D-82)."""
    prima = timezone.now()
    richiesta, _ = accedi("anna@example.org", gruppi=["segreteria"])
    utente = User.objects.get()
    assert utente.gruppi_letti_il >= prima
    prova = richiesta.session["account_authentication_methods"][0]
    richiesta.session["account_authentication_methods"] = [{**prova, "at": 0}]
    assert lettura_gruppi(richiesta, utente) == 0
    _, risposta = accedi("anna@example.org", gruppi=["segreteria"], richiesta=richiesta)
    assert risposta.headers["Location"] == "/"
    assert lettura_gruppi(richiesta, utente) >= prima.timestamp()
    assert tipi(utente) == {"SEGRETERIA"}


def test_rientrando_con_un_altro_account_non_resta_niente_del_primo():
    richiesta, _ = accedi("anna@example.org", uid="a", gruppi=["segreteria"])
    anna, chiave = User.objects.get(), richiesta.session.session_key
    richiesta.session["lettura_gruppi"] = [anna.pk, timezone.now().timestamp()]
    accedi("bea@example.org", uid="b", richiesta=richiesta)
    bea = User.objects.get(email="bea@example.org")
    assert richiesta.session["_auth_user_id"] == str(bea.pk)
    assert richiesta.session.session_key != chiave and "lettura_gruppi" not in richiesta.session
    assert lettura_gruppi(richiesta, anna) is None
