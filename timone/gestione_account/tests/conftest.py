"""Sestante, Tana e Plancia finti: nessuna chiamata esce davvero."""

import copy
import json
from urllib.parse import parse_qs

import httpx
import pytest
from allauth.socialaccount.models import SocialAccount

SSO = "https://sso.example.org"
TOKEN = {"tana": "t" * 40, "plancia": "p" * 40}


def account(pk, nome, **campi):
    return {
        "pk": pk,
        "uid": f"uid-{pk}",
        "username": f"persona{pk}",
        "name": nome,
        "email": f"persona{pk}@example.org",
        "is_active": True,
        "is_superuser": False,
        "last_login": "2027-01-01T09:30:00+01:00",
        "type": "internal",
        "groups_obj": [],
        "avatar": "data:image/png;base64,FOTO",
        "attributes": {"avatar": "data:image/png;base64,FOTO", "invito": {"da": "tana"}},
        **campi,
    }


def risposta_ruoli(codice, uid, /, **campi):
    persona = {
        "uid": uid,
        "esito": "trovata",
        "riconosciuta_per": "uid",
        "attiva": True,
        "ruoli": [
            {
                "codice": "RESPONSABILE",
                "etichetta": "Responsabile della base",
                "origine": "locale",
                "ambito": None,
                "dal": None,
                "al": "2027-09-30",
            }
        ],
        **campi,
    }
    return {
        "versione": 1,
        "piattaforma": codice,
        "generato_il": "2027-01-10T09:30:00+01:00",
        "persone": [persona],
    }


class Finti:
    """Risponde al posto di Sestante e delle piattaforme e ricorda le richieste ricevute."""

    def __init__(self):
        self.richieste: list[httpx.Request] = []
        self.account = {
            1: account(1, "Anna Rossi"),
            2: account(
                2,
                "Luca Bianchi",
                is_active=False,
                attributes={"piattaforme_consentite": ["tana"]},
            ),
        }
        self.io = {"uid": "uid-operatore", "groups": [{"name": "gestione-utenti", "pk": "x"}]}
        self.stato_api = 200
        self.durata = 900
        self.piattaforme = {}  # codice -> funzione(richiesta) -> httpx.Response

    def __call__(self, richiesta: httpx.Request) -> httpx.Response:
        self.richieste.append(richiesta)
        host, percorso = richiesta.url.host, richiesta.url.path
        if host == "sso.example.org":
            return self._sestante(richiesta, percorso)
        codice = host.split(".")[0]
        if codice in self.piattaforme:
            return self.piattaforme[codice](richiesta)
        uid = json.loads(richiesta.content)["persone"][0]["uid"]
        return httpx.Response(200, json=risposta_ruoli(codice, uid))

    def _sestante(self, richiesta, percorso):
        if percorso == "/application/o/token/":
            return httpx.Response(
                200, json={"access_token": "gettone-operatore", "expires_in": self.durata}
            )
        if percorso == "/application/o/revoke/":
            return httpx.Response(200, json={})
        assert richiesta.method == "GET", "solo letture"
        assert richiesta.headers["Authorization"] == "Bearer gettone-operatore"
        if self.stato_api != 200:
            return httpx.Response(self.stato_api, json={"detail": "no"})
        if percorso == "/api/v3/core/users/me/":
            return httpx.Response(200, json={"user": self.io, "users": []})
        if percorso == "/api/v3/core/users/":
            testo = richiesta.url.params["search"].lower()
            trovati = [
                a for a in self.account.values() if testo in (a["name"] + a["email"]).lower()
            ]
            conto = {"count": len(trovati), "current": 1, "total_pages": 1}
            return httpx.Response(200, json={"pagination": conto, "results": trovati})
        pk = int(percorso.rstrip("/").rsplit("/", 1)[1])
        if pk not in self.account:
            return httpx.Response(404, json={"detail": "no"})
        return httpx.Response(200, json=copy.deepcopy(self.account[pk]))

    def verso(self, host):
        return [r for r in self.richieste if r.url.host == host]

    def modulo(self, percorso):
        r = next(r for r in self.richieste if r.url.path == percorso)
        return {k: v[0] for k, v in parse_qs(r.content.decode()).items()}


@pytest.fixture
def finti(settings, monkeypatch):
    settings.SESTANTE_ORIGINE = SSO
    settings.SESTANTE_ACCOUNT_CLIENT_ID = "timone-account"
    settings.SESTANTE_ACCOUNT_CLIENT_SECRET = "segreto-di-prova"
    settings.RUOLI_PIATTAFORME = [
        {
            "codice": c,
            "nome": c.capitalize(),
            "indirizzo": f"https://{c}.example.org/api/integrazioni/v1/ruoli",
            "token": t,
        }
        for c, t in TOKEN.items()
    ]
    f = Finti()
    vero = httpx.Client
    monkeypatch.setattr(
        httpx, "Client", lambda **k: vero(**{**k, "transport": httpx.MockTransport(f)})
    )
    return f


@pytest.fixture
def operatore(crea_utente):
    """Gestisce gli account su Sestante; in Timone non ha nessun ruolo."""
    utente = crea_utente()
    SocialAccount.objects.create(
        user=utente,
        provider="sestante",
        uid="uid-operatore",
        extra_data={"userinfo": {"groups": ["gestione-utenti"]}},
    )
    return utente


@pytest.fixture
def collegato(finti, operatore, entra):
    """Client già passato da Sestante, con il giro vero di andata e ritorno."""
    client = entra(operatore)
    andata = client.get("/account/entra/").headers["Location"]
    stato = httpx.URL(andata).params["state"]
    client.get("/account/ritorno/", {"code": "c-1", "state": stato})
    return client
