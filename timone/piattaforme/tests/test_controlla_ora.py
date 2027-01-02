"""«Controlla ora» (D-81, timone#33)."""

import datetime

import pytest
from django.core.cache import cache
from django.utils import timezone

from timone.piattaforme import fonti
from timone.piattaforme.models import Controllo

QUADRO = "/piattaforme/"


@pytest.fixture
def controlli(monkeypatch, server, pubblicate):
    """Quante volte si sono rilette le versioni pubblicate. Di base l'ultimo controllo è vecchio."""
    cache.clear()
    fatti = []
    monkeypatch.setattr(fonti, "controlla", lambda: fatti.append(1))
    return fatti


@pytest.fixture
def attivo(server, tmp_path):
    (tmp_path / "lettura-installata").touch()
    return tmp_path / "leggi-stato"


def _premi(client) -> str:
    return client.post(QUADRO, {"azione": "controlla"}, follow=True).content.decode()


def test_chiede_la_lettura_e_aspetta(entra, crea_utente, controlli, attivo, server):
    server(ore=1)
    client = entra(crea_utente("TECNICO"))
    assert "data-in-attesa" not in client.get(QUADRO).content.decode()
    assert "data-in-attesa" in _premi(client)
    assert attivo.read_bytes() == b"" and controlli == [1]
    server()  # il server ha risposto
    assert "data-in-attesa" not in client.get(QUADRO).content.decode()


def test_se_il_server_non_risponde_lo_dice_una_volta(entra, crea_utente, controlli, attivo, server):
    server(ore=1)
    client = entra(crea_utente("TECNICO"))
    _premi(client)
    sessione = client.session
    vecchia = timezone.now() - datetime.timedelta(minutes=3)
    sessione["piattaforme_lettura_chiesta"] = vecchia.isoformat()
    sessione.save()
    pagina = client.get(QUADRO).content.decode()
    assert "data-scaduta" in pagina and "data-in-attesa" not in pagina
    assert "data-scaduta" not in client.get(QUADRO).content.decode()


def test_non_ancora_attivato_sul_server(entra, crea_utente, controlli, tmp_path):
    pagina = _premi(entra(crea_utente("TECNICO")))
    assert "ogni ora" in pagina and "data-in-attesa" not in pagina
    assert not (tmp_path / "leggi-stato").exists() and controlli == [1]


def test_versioni_pubblicate_al_massimo_ogni_dieci_minuti(entra, crea_utente, controlli, attivo):
    Controllo.objects.update(controllato_il=timezone.now() - datetime.timedelta(minutes=9))
    client = entra(crea_utente("TECNICO"))
    assert "ogni 10 minuti" in _premi(client)
    assert controlli == [] and attivo.exists()  # il server si rilegge comunque
    Controllo.objects.update(controllato_il=timezone.now() - datetime.timedelta(minutes=11))
    _premi(client)
    assert controlli == [1]


def test_limite_e_permessi(entra, crea_utente, controlli, attivo):
    client = entra(crea_utente("TECNICO"))
    for _ in range(4):
        _premi(client)
    attivo.unlink()
    assert "Troppi controlli" in _premi(client) and not attivo.exists()
    client = entra(crea_utente("SEGRETERIA"))
    assert client.post(QUADRO, {"azione": "controlla"}).status_code == 403
    assert not attivo.exists()
