"""Versioni, quadro e lettura delle fonti (D-81)."""

import datetime

import httpx
import pytest
from django.utils import timezone

from timone.piattaforme import fonti
from timone.piattaforme import server as lettore
from timone.piattaforme.confronto import piu_recente, stabile
from timone.piattaforme.elenco import APPLICATIVI, PIATTAFORME
from timone.piattaforme.models import Controllo
from timone.piattaforme.quadro import componi


@pytest.mark.parametrize(
    ("nuova", "attuale", "atteso"),
    [
        ("v1.10.0", "v1.9.9", True),
        ("3.0.0a11", "3.0.0-alpha.11", False),
        ("3.0.0-alpha.11", "3.0.0a11", False),
        ("3.0.0", "3.0.0a11", True),
        ("3.0.0a12", "3.0.0-alpha.11", True),
        ("3.0.0b1", "3.0.0a12", True),
        ("v2.5", "2.5.0", False),
        ("v1.0.0", "", None),
        (None, "v1.0.0", None),
        ("ultima", "v1.0.0", None),
    ],
)
def test_confronto(nuova, attuale, atteso):
    assert piu_recente(nuova, attuale) is atteso


def test_solo_versioni_stabili():
    assert stabile("18.7") and not stabile("19rc1") and not stabile("3.0.0a11")


def _voce(codice, voce):
    return next(v for v in componi().riga(codice).voci if v.codice == voce)


def test_tutto_a_posto(server, pubblicate):
    assert {r.riepilogo[0] for r in componi().righe} == {"A posto"}


def test_cosa_e_indietro_va_in_cima(server, pubblicate):
    server(plancia={"applicativi": {"redis": "8.8.4"}, "versione": "v1.9.0"})
    prima = componi().righe[0]
    assert prima.piattaforma.codice == "plancia"
    assert {(v.codice, v.ultima) for v in prima.aperte} == {
        ("versione", "v2.0.0"),
        ("redis", "8.8.6"),
    }


def test_sestante_segue_l_ultimo_commit(server, pubblicate):
    pubblicate(sestante={"commit": "b" * 40, "del": "2027-01-02T10:00:00+01:00"})
    assert _voce("sestante", "versione").aperta
    # Il controllo è giornaliero: un server aggiornato dopo non risulta indietro
    pubblicate(sestante={"commit": "b" * 40, "del": "2026-12-31T10:00:00+01:00"})
    assert _voce("sestante", "versione").stato == "aggiornata"


def test_frontend_fuori_da_una_release(server, pubblicate):
    server(frontend={"versione": None})
    assert _voce("frontend", "versione").stato == "aggiornata"  # modifica dopo la release
    server(frontend={"versione": None, "commit_del": "2026-12-01T10:00:00+01:00"})
    assert _voce("frontend", "versione").aperta
    server(frontend={"versione": None, "commit": None, "commit_del": None})
    assert _voce("frontend", "versione").stato == "ignota"


def test_linee_guida_e_tema(server, pubblicate):
    pubblicate(
        tema={"versione": "3.0.0a12"},
        **{"linee-guida": {"versione": "v2.5", "dichiarate": {"timone": "v2.4"}}},
    )
    assert _voce("timone", "linee-guida").aperta and _voce("timone", "tema").aperta
    assert _voce("plancia", "linee-guida").stato == "ignota"


def test_serie_nuova_solo_quando_serve(server, pubblicate):
    # La 18 è mantenuta ancora a lungo: la 19 si nomina ma non è da fare
    assert [v.codice for v in componi().riga("timone").applicativi].count("postgresql-serie") == 0
    assert "serie 19" in _voce("timone", "postgresql").nota
    presto = (timezone.localdate() + datetime.timedelta(days=30)).isoformat()
    pubblicate(
        postgresql=[
            {"serie": "19", "ultima": "19.0", "fine": ""},
            {"serie": "18", "ultima": "18.7", "fine": presto},
        ]
    )
    assert _voce("timone", "postgresql-serie").aperta
    server(sestante={"applicativi": {"authentik": "2026.8.6"}})
    aperte = {v.codice: v.ultima for v in componi().riga("sestante").aperte}
    assert aperte == {"authentik": "2026.8.7", "authentik-serie": "2026.11.1"}


def test_serie_finita_senza_una_piu_recente_non_e_aggiornata(server, pubblicate):
    pubblicate(nginx=[{"serie": "1.30", "ultima": "1.30.9", "fine": "finita"}])
    assert _voce("timone", "nginx").stato == "ignota"


@pytest.mark.parametrize(
    "contenuto",
    [None, "", "{", "[]", '{"formato": 2, "piattaforme": {}}', '{"formato": 1, "piattaforme": []}'],
)
def test_file_assente_o_rovinato(settings, server, pubblicate, contenuto):
    if contenuto is None:
        settings.STATO_PIATTAFORME_FILE.unlink()
    else:
        settings.STATO_PIATTAFORME_FILE.write_text(contenuto)
    righe = [r for r in componi().righe if r.piattaforma.sul_server]
    assert {r.riepilogo[0] for r in righe} == {"Dati non disponibili"}


def test_valori_strani_non_passano(server, pubblicate):
    server(
        timone={
            "versione": "<b>",
            "commit": 5,
            "commit_del": "ieri",
            "tema": ["x"],
            "applicativi": {"nginx": "password", "altro": "1.0"},
            "backup": "no",
            "errori": "no",
        }
    )
    assert lettore.leggi().piattaforme["timone"] == lettore.Installata(applicativi={})


def test_una_lettura_vecchia_non_dice_mai_aggiornato(server, pubblicate):
    server(ore=30)
    for riga in componi().righe:
        if riga.piattaforma.sul_server:
            assert riga.versione.stato == "ignota" and riga.applicativi is None


def test_ultime_versioni_troppo_vecchie(server, pubblicate):
    pubblicate(giorni=8)
    assert {v.stato for r in componi().righe for v in r.voci} == {"ignota"}


# --- Fonti --------------------------------------------------------------------------------

LINEE = "**Versione 2.5** — vedi"
REGISTRO = """| Piattaforma | Repo | Archetipo | Sottodominio | Linee guida | Note |
|---|---|---|---|---|---|
| Timone – Amministrazione | `timone` | A | `segreteria` | v2.5 | in produzione; v9.9 |
| Altro | `altro` | A | — | da dichiarare | |
"""


def _risposte(url):
    if "releases/latest" in url:
        return {"tag_name": "v2.1.0", "published_at": "2027-01-02T10:00:00Z"}
    if "/tags?" in url:
        return [{"name": n, "commit": {"sha": "d" * 40}} for n in ("v1.9.0", "v1.10.0", "v2.0rc1")]
    if "/commits/" in url:
        return {"sha": "c" * 40, "commit": {"committer": {"date": "2027-01-02T05:46:26Z"}}}
    if "pypi.org" in url:
        intero, ritirato = [{"yanked": False}], [{"yanked": True}]
        return {"releases": {"2.9.0": intero, "3.0.0a11": intero, "3.0.0a12": ritirato, "4.0": []}}
    if url.endswith("LINEE-GUIDA.md"):
        return LINEE
    if url.endswith("REGISTRO.md"):
        return REGISTRO
    return [
        {"cycle": "1.31", "latest": "1.31.2", "eol": False},
        {"cycle": "1.30", "latest": "1.30.9", "eol": "2027-04-01"},
        {"cycle": "1.32", "latest": "1.32.0rc1", "eol": False},
        {"cycle": "1.28", "latest": "1.28.3", "eol": True},
    ]


@pytest.fixture
def rete(monkeypatch):
    chieste = []

    def leggi(url):
        chieste.append(url)
        dati = _risposte(url)
        return httpx.Response(200, **({"text": dati} if isinstance(dati, str) else {"json": dati}))

    monkeypatch.setattr(fonti, "_leggi", leggi)
    return chieste


def test_controlla_legge_tutte_le_fonti(rete, db):
    riga = fonti.controlla()
    assert riga.errori == []
    assert set(riga.fonti) == {p.codice for p in PIATTAFORME} | set(APPLICATIVI) | {"linee-guida"}
    assert fonti.dati(riga, "timone")["versione"] == "v2.1.0"
    assert fonti.dati(riga, "frontend")["versione"] == "v1.10.0"
    assert fonti.dati(riga, "sestante")["commit"] == "c" * 40
    assert fonti.dati(riga, "tema")["versione"] == "3.0.0a11"
    assert fonti.dati(riga, "linee-guida") == {"versione": "v2.5", "dichiarate": {"timone": "v2.5"}}
    # nginx: le serie dispari sono di sviluppo; ovunque niente versioni preliminari
    assert [s["serie"] for s in fonti.dati(riga, "nginx")] == ["1.30", "1.28"]
    assert [s["fine"] for s in fonti.dati(riga, "redis")] == ["", "2027-04-01", "finita"]
    assert all(url.startswith("https://") for url in rete)


def test_una_fonte_che_fallisce_tiene_il_valore_di_prima(rete, monkeypatch, pubblicate):
    buona = fonti._leggi

    def leggi(url):
        if "endoflife.date" in url:
            raise httpx.ConnectTimeout("lenta")
        if "/timone/releases" in url:
            return httpx.Response(200, json=["forma inattesa"])
        return buona(url)

    monkeypatch.setattr(fonti, "_leggi", leggi)
    riga = fonti.controlla()
    assert riga.errori == ["Timone", *APPLICATIVI.values()]
    assert fonti.dati(riga, "timone")["versione"] == "v2.0.0"


def test_controllo_una_volta_al_giorno(rete, db, settings):
    fonti.controllo_periodico()
    assert rete == []  # spento fuori dalla produzione
    settings.AGGIORNAMENTI_CONTROLLO_RELEASE = True
    fonti.controllo_periodico()
    quante = len(rete)
    fonti.controllo_periodico()
    assert quante and len(rete) == quante
    Controllo.objects.update(controllato_il=timezone.now() - datetime.timedelta(hours=25))
    fonti.controllo_periodico()
    assert len(rete) == 2 * quante


def test_risposta_troppo_grande(monkeypatch):
    trasporto = httpx.MockTransport(lambda richiesta: httpx.Response(200, content=b"x" * 100))
    monkeypatch.setattr(httpx, "stream", httpx.Client(transport=trasporto).stream)
    assert fonti._leggi("https://example.org/").text == "x" * 100
    monkeypatch.setattr(fonti, "MASSIMO", 10)
    with pytest.raises(fonti.FonteNonValida):
        fonti._leggi("https://example.org/")
