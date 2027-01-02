"""Prove di scripts/stato_piattaforme.py con un docker finto e repo git temporanei."""

import json
import os
import re
import stat
import subprocess
import sys
from pathlib import Path

import pytest

RADICE = Path(__file__).resolve().parent.parent
SCRIPT = RADICE / "scripts" / "stato_piattaforme.py"
SEGRETO = "SEGRETISSIMO-non-deve-uscire"

# Docker finto: di un container stampa quello che stamperebbe il modello ricevuto, cioè solo le
# variabili nominate nel modello. Con «indiscreto» le stampa tutte.
DOCKER_FINTO = r"""
import json, os, re, sys
base = os.environ["DOCKER_FINTO"]
with open(base) as f:
    dati = json.load(f)
argomenti = sys.argv[1:]
with open(base + ".chiamate", "a") as f:
    f.write(json.dumps(argomenti) + "\n")
if dati.get("guasto"):
    print(dati["guasto"], file=sys.stderr)
    sys.exit(1)
if argomenti[0] == "ps":
    cartella = argomenti[-1].split("working_dir=", 1)[1]
    for i, c in enumerate(dati["contenitori"]):
        if c["cartella"] == cartella:
            print(f"id{i}")
elif argomenti[0] == "inspect":
    modello = argomenti[argomenti.index("--format") + 1]
    ammesse = re.findall(r'eq \$nome "(\w+)"', modello)
    for identificativo in argomenti[3:]:
        c = dati["contenitori"][int(identificativo[2:])]
        print("contenitore")
        print("immagine", json.dumps(c["immagine"]))
        print("etichetta", json.dumps(c.get("etichetta", "")))
        for voce in c.get("env", []):
            if dati.get("indiscreto") or voce.split("=")[0] in ammesse:
                print("variabile", json.dumps(voce))
        print()
"""


def git(cartella: Path, *argomenti: str) -> str:
    ambiente = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    ambiente.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    comando = ["git", "-C", str(cartella), "-c", "user.name=Prova"]
    comando += ["-c", "user.email=prova@example.org", *argomenti]
    return subprocess.run(
        comando, check=True, capture_output=True, text=True, env=ambiente
    ).stdout.strip()


def repo(cartella: Path, tag: str | None = None) -> str:
    cartella.mkdir(parents=True)
    git(cartella, "init", "--quiet")
    git(cartella, "commit", "--quiet", "--allow-empty", "-m", "primo")
    if tag:
        git(cartella, "tag", tag)
    return git(cartella, "rev-parse", "HEAD")


def archivio(cartella: Path, nome: str, byte: int, istante: int) -> None:
    cartella.mkdir(parents=True, exist_ok=True)
    (cartella / nome).write_bytes(b"x" * byte)
    os.utime(cartella / nome, (istante, istante))


class Server:
    def __init__(self, base: Path) -> None:
        self.base = base
        self.uscita = base / "stato" / "stato.json"
        self.conf = base / "piattaforme.conf"
        self.docker = base / "docker.json"
        bin_ = base / "bin"
        bin_.mkdir()
        (bin_ / "docker").write_text(f"#!{sys.executable}\n{DOCKER_FINTO}")
        (bin_ / "docker").chmod(0o755)
        self.ambiente = {
            **os.environ,
            "PATH": f"{bin_}{os.pathsep}{os.environ['PATH']}",
            "DOCKER_FINTO": str(self.docker),
        }
        self.contenitori: list[dict[str, object]] = []
        self.opzioni_docker: dict[str, object] = {}

    def elenco(self, *codici: str) -> None:
        righe = [f"{c}|{self.base / c}" for c in codici]
        self.conf.write_text("# prova\n\n" + "\n".join(righe) + "\n")

    def contenitore(
        self, codice: str, *env: str, immagine: str = "x:1", etichetta: str = ""
    ) -> None:
        self.contenitori.append(
            {
                "cartella": str(self.base / codice),
                "immagine": immagine,
                "etichetta": etichetta,
                "env": list(env),
            }
        )

    def lancia(self, *altre: str) -> subprocess.CompletedProcess[str]:
        self.docker.write_text(json.dumps({"contenitori": self.contenitori, **self.opzioni_docker}))
        comando = [sys.executable, "-I", str(SCRIPT), "--conf", str(self.conf)]
        comando += ["--uscita", str(self.uscita), *altre]
        return subprocess.run(
            comando, capture_output=True, text=True, env=self.ambiente, check=False, timeout=120
        )

    def leggi(self) -> dict:
        esito = self.lancia()
        assert esito.returncode == 0, esito.stderr
        return json.loads(self.uscita.read_text())["piattaforme"]


@pytest.fixture
def server(tmp_path: Path) -> Server:
    return Server(tmp_path)


def test_caso_completo(server):
    cartella = server.base / "timone"
    commit = repo(cartella, "v1.3.3")
    (cartella / "uv.lock").write_text(
        '[[package]]\nname = "altro"\nversion = "9.9"\ndependencies = [\n'
        '    { name = "django-agesci-campania-theme" },\n]\n\n'
        '[[package]]\nname = "django-agesci-campania-theme"\nversion = "3.0.0a11"\n'
    )
    archivio(cartella / "backups", "timone-20270101-040000.tar.gz", 12, 1_800_000_000)
    server.contenitore("timone", "PYTHON_VERSION=3.14.11", "PATH=/bin")
    server.contenitore("timone", "NGINX_VERSION=1.30.9")
    server.contenitore("timone", "PG_VERSION=18.7-1.pgdg13+5")
    server.elenco("timone")

    esito = server.lancia()

    assert esito.returncode == 0, esito.stderr
    stato = json.loads(server.uscita.read_text())
    assert set(stato) == {"formato", "letto_il", "piattaforme"}
    assert stato["formato"] == 1
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d", stato["letto_il"])
    timone = stato["piattaforme"]["timone"]
    quando = timone["backup"].pop("quando")
    assert quando.startswith("2027-01-1") and "T" in quando
    assert timone.pop("commit_del").startswith(git(cartella, "log", "-1", "--format=%cI")[:10])
    assert timone == {
        "versione": "v1.3.3",
        "commit": commit,
        "tema": "3.0.0a11",
        "applicativi": {"postgresql": "18.7", "nginx": "1.30.9", "python": "3.14.11"},
        "backup": {"byte": 12},
        "errori": [],
    }


def test_piattaforme_che_mancano_non_bloccano_le_altre(server):
    repo(server.base / "buona")
    (server.base / "senza-git").mkdir()
    server.elenco("assente", "senza-git", "buona")
    with server.conf.open("a") as f:
        f.write("riga storta\nrelativa|cartella/relativa\n")

    piattaforme = server.leggi()

    assert list(piattaforme) == ["assente", "senza-git", "buona"]
    assente = piattaforme["assente"]
    assert assente.pop("errori") == ["Cartella della piattaforma non trovata."]
    assert set(assente.values()) == {None}
    assert piattaforme["senza-git"]["commit"] is None
    assert "La cartella non è un repository git." in piattaforme["senza-git"]["errori"]
    assert len(piattaforme["buona"]["commit"]) == 40
    # Senza tag sul commit non c'è una versione, e non è un errore
    assert piattaforme["buona"]["versione"] is None
    assert piattaforme["buona"]["tema"] is None
    assert not [e for e in piattaforme["buona"]["errori"] if "Tema" in e or "git" in e]


def test_una_cartella_dentro_un_repo_non_ne_prende_la_versione(server):
    repo(server.base / "sopra", "v9.9.9")
    (server.base / "sopra" / "sotto").mkdir()
    server.conf.write_text(f"sotto|{server.base / 'sopra' / 'sotto'}\n")

    assert server.leggi()["sotto"]["commit"] is None


def test_container_fermi(server):
    repo(server.base / "p")
    server.elenco("p")

    p = server.leggi()["p"]

    assert p["applicativi"] is None
    assert "Nessun container acceso." in p["errori"]
    assert p["commit"]


def test_docker_guasto_senza_il_suo_messaggio(server):
    repo(server.base / "p")
    server.elenco("p")
    server.opzioni_docker = {"guasto": SEGRETO}

    esito = server.lancia()

    assert esito.returncode == 0
    p = json.loads(server.uscita.read_text())["piattaforme"]["p"]
    assert p["applicativi"] is None
    assert "Docker non risponde: container non letti." in p["errori"]
    assert SEGRETO not in server.uscita.read_text() + esito.stdout + esito.stderr


@pytest.mark.parametrize("indiscreto", [False, True])
def test_i_segreti_non_escono(server, indiscreto):
    cartella = server.base / "p"
    repo(cartella)
    (cartella / ".env").write_text(
        f"POSTGRES_PASSWORD={SEGRETO}\nBACKUP_DIR=copie\nDJANGO_SECRET_KEY={SEGRETO}\n"
    )
    archivio(cartella / "copie", "p-20270101-040000.tar.gz", 1, 1_800_000_000)
    server.contenitore(
        "p",
        f"POSTGRES_PASSWORD={SEGRETO}",
        f"XPG_VERSION=7.7.7-{SEGRETO}",
        f"PG_VERSION_X={SEGRETO}",
        f"NGINX_VERSION={SEGRETO}",
        "PG_VERSION=18.7",
    )
    server.contenitore("p", f"SEGRETO={SEGRETO}", immagine=SEGRETO, etichetta=SEGRETO)
    server.elenco("p")
    # Anche se docker stampasse tutto, lo script usa solo le variabili ammesse
    server.opzioni_docker = {"indiscreto": indiscreto}

    for opzioni in ([], ["--mostra"]):
        esito = server.lancia(*opzioni)
        assert esito.returncode == 0, esito.stderr
        assert SEGRETO not in esito.stdout + esito.stderr
    assert SEGRETO not in server.uscita.read_text()
    p = json.loads(server.uscita.read_text())["piattaforme"]["p"]
    assert p["applicativi"] == {"postgresql": "18.7"}
    assert p["backup"]["byte"] == 1


def test_il_modello_chiede_solo_le_variabili_ammesse(server):
    repo(server.base / "p")
    server.contenitore("p")
    server.elenco("p")
    server.leggi()

    chiamate = [json.loads(r) for r in Path(f"{server.docker}.chiamate").read_text().splitlines()]
    assert [c[0] for c in chiamate] == ["ps", "inspect"]
    assert chiamate[0][-1] == f"label=com.docker.compose.project.working_dir={server.base / 'p'}"
    modello = chiamate[1][chiamate[1].index("--format") + 1]
    assert re.findall(r'eq \$nome "(\w+)"', modello) == [
        "CADDY_VERSION",
        "PG_VERSION",
        "REDIS_VERSION",
        "NGINX_VERSION",
        "PYTHON_VERSION",
    ]
    # L'elenco delle variabili si usa una volta sola, per scorrerlo e filtrarlo
    assert modello.count(".Config.Env") == 1 and "{{range .Config.Env}}" in modello
    assert modello.count("println .") == 0 and modello.count("(json .)") == 1
    assert re.search(
        r'\{\{if or [^}]+\}\}\{\{println "variabile" \(json \.\)\}\}\{\{end\}\}', modello
    )
    assert not re.search(r"\{\{\s*(json\s+)?\.(Config)?\s*\}\}", modello)


def test_versioni_sporche_authentik_e_la_piu_vecchia(server):
    repo(server.base / "p")
    server.contenitore("p", "CADDY_VERSION=v2.11.9", "REDIS_VERSION=8.12.2")
    server.contenitore("p", "REDIS_VERSION=8.9.1-alpine", "NGINX_VERSION=latest")
    server.contenitore("p", "PYTHON_VERSION=3.15.0b4", "PG_VERSION=19~beta1-1.pgdg13+1")
    server.contenitore(
        "p",
        "PYTHON_VERSION=3.14.11",
        immagine="ghcr.io/goauthentik/server:2026.8.7",
        etichetta="2026.8.7",
    )
    # L'etichetta vale solo per Authentik
    server.contenitore("p", etichetta="5.5.5")
    server.elenco("p")

    assert server.leggi()["p"]["applicativi"] == {
        "caddy": "2.11.9",
        "authentik": "2026.8.7",
        "redis": "8.9.1",
    }


def test_nessuna_versione_riconosciuta_vale_null(server):
    repo(server.base / "p")
    server.contenitore("p", "NGINX_VERSION=mainline")
    server.elenco("p")

    assert server.leggi()["p"]["applicativi"] is None


def test_tema_da_npm(server):
    chiave = "node_modules/@agesci-campania/theme"
    for codice in ("con-lock", "lock-in-radice", "solo-richiesta", "intervallo", "rotto"):
        repo(server.base / codice)
        (server.base / codice / "frontend").mkdir()
    lock = json.dumps({"packages": {chiave: {"version": "3.0.0-alpha.11"}}})
    # uv.lock senza tema: si passa al file successivo
    (server.base / "con-lock" / "uv.lock").write_text('[[package]]\nname = "django"\n')
    (server.base / "con-lock" / "frontend" / "package-lock.json").write_text(lock)
    (server.base / "lock-in-radice" / "package-lock.json").write_text(lock)
    for codice, richiesta in (("solo-richiesta", "3.0.0-alpha.11"), ("intervallo", "^3.0.0")):
        (server.base / codice / "frontend" / "package.json").write_text(
            json.dumps({"dependencies": {"@agesci-campania/theme": richiesta}})
        )
    (server.base / "rotto" / "package-lock.json").write_text("{")
    server.elenco("con-lock", "lock-in-radice", "solo-richiesta", "intervallo", "rotto")

    piattaforme = server.leggi()

    assert {c: p["tema"] for c, p in piattaforme.items()} == {
        "con-lock": "3.0.0-alpha.11",
        "lock-in-radice": "3.0.0-alpha.11",
        "solo-richiesta": "3.0.0-alpha.11",
        "intervallo": None,
        "rotto": None,
    }
    assert "Tema: package-lock.json non leggibile." in piattaforme["rotto"]["errori"]
    assert not [e for e in piattaforme["intervallo"]["errori"] if "Tema" in e]


def test_il_backup_piu_recente_e_non_quelli_a_meta(server):
    cartella = server.base / "p"
    repo(cartella)
    copie = server.base / "altrove"
    (cartella / ".env").write_text(f'BACKUP_DIR="{copie}"\n')
    archivio(copie, "p-20270101-040000.tar.gz", 3, 1_800_000_000)
    # Conta la data del file, non quella nel nome
    archivio(copie, "p-20260101-040000-1.3.3.tar.gz", 99, 1_900_000_000)
    archivio(copie, "p-20261231-040000.tar.gz", 5, 1_850_000_000)
    archivio(copie, ".p-20270102-040000.tar.gz", 7, 1_990_000_000)
    archivio(copie, ".p-20270102-040000.tar.gz.parziale", 7, 1_990_000_000)
    archivio(copie, "p-db-20270102-040000.sql.gz", 7, 1_990_000_000)
    server.elenco("p")

    assert server.leggi()["p"]["backup"]["byte"] == 5


def test_senza_archivi(server):
    repo(server.base / "p")
    server.elenco("p")

    p = server.leggi()["p"]

    assert p["backup"] is None
    assert "Nessun archivio di backup." in p["errori"]


def test_scrittura_atomica(server):
    server.elenco()
    server.uscita.parent.mkdir()
    server.uscita.write_text("vecchio")
    prima = server.uscita.stat().st_ino

    assert server.leggi() == {}
    assert server.uscita.stat().st_ino != prima
    assert stat.S_IMODE(server.uscita.stat().st_mode) == 0o644
    assert [f.name for f in server.uscita.parent.iterdir()] == ["stato.json"]


@pytest.mark.skipif(os.geteuid() == 0, reason="root scrive anche nelle cartelle in sola lettura")
def test_se_non_riesce_a_scrivere_esce_con_errore(server):
    server.elenco()
    server.uscita.parent.mkdir()
    server.uscita.write_text("vecchio")
    server.uscita.parent.chmod(0o555)
    try:
        esito = server.lancia()
    finally:
        server.uscita.parent.chmod(0o755)

    assert esito.returncode != 0
    assert "Non riesco a scrivere" in esito.stderr
    assert server.uscita.read_text() == "vecchio"


def test_mostra_non_scrive_e_senza_elenco_esce_con_errore(server):
    server.elenco()
    esito = server.lancia("--mostra")
    assert json.loads(esito.stdout)["piattaforme"] == {}
    assert not server.uscita.exists()

    server.conf.unlink()
    assert server.lancia().returncode != 0
    assert not server.uscita.exists()


def test_la_cartella_esiste_gia_al_checkout():
    """Al primo aggiornamento la crea git, non Docker (che la farebbe di root)."""
    segnaposto = "stato-piattaforme/.gitkeep"
    assert (RADICE / segnaposto).is_file()
    ignora = (RADICE / ".gitignore").read_text()
    assert "\n/stato-piattaforme/*\n!/stato-piattaforme/.gitkeep\n" in ignora
    assert os.access(RADICE / "scripts" / "stato-piattaforme.sh", os.X_OK)


@pytest.mark.parametrize(("gestito", "chiamate"), [("", "installa\nleggi\n"), ("1", "")])
def test_al_primo_aggiornamento_ci_pensa_il_vecchio_script(gestito, chiamate):
    """aggiorna.sh della v1.3.3 chiama solo allinea_aggiornamenti_systemd."""
    comandi = f"""
        set -euo pipefail
        source scripts/_comune.sh
        source scripts/_timone.sh
        installa_stato_systemd() {{ echo installa; }}
        leggi_stato_piattaforme() {{ echo leggi; }}
        STATO_PIATTAFORME_GESTITO={gestito}
        allinea_aggiornamenti_systemd
    """
    esito = subprocess.run(
        ["bash", "-c", comandi], cwd=RADICE, capture_output=True, text=True, check=True
    )
    # Dove le unit dell'aggiornamento dal web sono installate, seguono altri messaggi
    assert esito.stdout.startswith(chiamate)
    assert ("installa" in esito.stdout) == bool(chiamate)
