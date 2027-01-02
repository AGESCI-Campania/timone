"""«Controlla ora» sul server: la richiesta si toglie sempre e l'unità è quella attesa."""

import shutil
import subprocess
from pathlib import Path

import pytest

RADICE = Path(__file__).resolve().parent.parent


@pytest.fixture
def copia(tmp_path):
    """Una copia degli script con un elenco vuoto: non legge niente del computer."""
    (tmp_path / "scripts").mkdir()
    for nome in ("stato-piattaforme.sh", "stato_piattaforme.py"):
        shutil.copy(RADICE / "scripts" / nome, tmp_path / "scripts")
    (tmp_path / "scripts" / "piattaforme.conf").write_text("")
    (tmp_path / "aggiornamenti").mkdir()
    return tmp_path


def _lancia(copia, *opzioni):
    comando = [str(copia / "scripts" / "stato-piattaforme.sh"), *opzioni]
    return subprocess.run(comando, capture_output=True, text=True, check=True, timeout=30)


def test_la_richiesta_si_toglie_e_si_legge(copia):
    richiesta = copia / "aggiornamenti" / "leggi-stato"
    richiesta.write_text("testo che nessuno deve leggere")
    _lancia(copia)
    assert not richiesta.exists() and (copia / "stato-piattaforme" / "stato.json").exists()


def test_una_richiesta_strana_non_fa_danni(copia):
    """La cartella la scrive anche il container: un collegamento o una cartella non fermano il giro."""
    richiesta, altrove = copia / "aggiornamenti" / "leggi-stato", copia / "altrove"
    altrove.mkdir()
    (altrove / "file").touch()
    richiesta.symlink_to(altrove)
    _lancia(copia)
    assert not richiesta.is_symlink() and (altrove / "file").exists()
    richiesta.mkdir()
    _lancia(copia)
    assert not richiesta.exists()


def test_mostra_non_consuma_la_richiesta(copia):
    richiesta = copia / "aggiornamenti" / "leggi-stato"
    richiesta.touch()
    _lancia(copia, "--mostra")
    assert richiesta.exists()


def test_unita(copia):
    shutil.copy(RADICE / "scripts" / "_timone.sh", copia / "scripts")
    esito = subprocess.run(
        ["bash", "-c", "source scripts/_timone.sh && unita_lettura_subito"],
        cwd=copia,
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    assert f"PathExists={copia.resolve()}/aggiornamenti/leggi-stato" in esito.stdout
    assert "Unit=timone-stato.service" in esito.stdout
