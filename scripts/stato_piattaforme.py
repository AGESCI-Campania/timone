"""Scrive le versioni delle piattaforme del server in stato-piattaforme/stato.json.

Gira sul server, fuori dai container, come utente delle app: solo libreria standard e Python
3.10. Legge repo git, file dei pacchetti, container accesi e archivi di backup; non modifica
niente. Nel file finiscono solo versioni e date.

Segreti: le variabili dei container e i file .env contengono password. A `docker inspect` si
chiedono solo le variabili di VARIABILI, quindi le altre non arrivano a questo processo; di
.env si usa solo la riga BACKUP_DIR. Gli errori sono frasi fisse: mai l'output dei comandi.

Uso:  scripts/stato-piattaforme.sh [--conf FILE] [--uscita FILE] [--mostra]
"""

import argparse
import contextlib
import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

RADICE = Path(__file__).resolve().parent.parent
CONF = RADICE / "scripts" / "piattaforme.conf"
USCITA = RADICE / "stato-piattaforme" / "stato.json"
ATTESA_SECONDI = 20

# Le sole variabili dei container che si chiedono a docker, con l'applicativo che descrivono
VARIABILI = {
    "CADDY_VERSION": "caddy",
    "PG_VERSION": "postgresql",
    "REDIS_VERSION": "redis",
    "NGINX_VERSION": "nginx",
    "PYTHON_VERSION": "python",
}
APPLICATIVI = ("caddy", "authentik", "postgresql", "redis", "nginx", "python")
IMMAGINE_AUTHENTIK = "goauthentik/server"
ETICHETTA_VERSIONE = "org.opencontainers.image.version"

_CONDIZIONE = " ".join(f'(eq $nome "{nome}")' for nome in VARIABILI)
# Modello di `docker inspect --format`. Di .Config.Env stampa solo le voci con il nome esatto
# di una variabile ammessa: non aggiungere mai una stampa dell'intero elenco.
MODELLO = (
    '{{println "contenitore"}}'
    '{{println "immagine" (json .Config.Image)}}'
    f'{{{{println "etichetta" (json (index .Config.Labels "{ETICHETTA_VERSIONE}"))}}}}'
    "{{range .Config.Env}}"
    '{{$nome := index (split . "=") 0}}'
    f'{{{{if or {_CONDIZIONE}}}}}{{{{println "variabile" (json .)}}}}{{{{end}}}}'
    "{{end}}"
)

PACCHETTO_PYTHON = "django-agesci-campania-theme"
PACCHETTO_NPM = "@agesci-campania/theme"


def esegui(comando: list[str]) -> str | None:
    """Output del comando, o None se manca, fallisce o non risponde in tempo."""
    # Le variabili GIT_* (es. GIT_DIR) farebbero leggere un altro repo
    ambiente = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    try:
        esito = subprocess.run(
            comando,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env=ambiente,
            timeout=ATTESA_SECONDI,
            check=False,
            text=True,
            errors="replace",
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return esito.stdout if esito.returncode == 0 else None


def numero_versione(testo: object) -> str | None:
    """«v2.11.9» e «18.7-1.pgdg13+5» diventano «2.11.9» e «18.7»; il resto si scarta."""
    if not isinstance(testo, str):
        return None
    trovato = re.fullmatch(r"v?(\d+(?:\.\d+)+)(?:[-+~][0-9A-Za-z.+~_-]*)?", testo, re.ASCII)
    return trovato.group(1) if trovato else None


def _ordine(versione: str) -> tuple[int, ...]:
    return tuple(int(parte) for parte in versione.split("."))


def leggi_git(cartella: Path, errori: list[str]) -> dict[str, str | None]:
    dati: dict[str, str | None] = {"versione": None, "commit": None, "commit_del": None}
    # Senza questo controllo git risalirebbe al repo di una cartella superiore
    if not (cartella / ".git").exists():
        errori.append("La cartella non è un repository git.")
        return dati
    git = ["git", "-C", str(cartella)]
    commit = (esegui([*git, "rev-parse", "--verify", "HEAD"]) or "").strip()
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        errori.append("Git non riesce a leggere il repository.")
        return dati
    dati["commit"] = commit
    data = (
        esegui([*git, "log", "-1", "--no-show-signature", "--format=%cI", commit]) or ""
    ).strip()
    if data:
        dati["commit_del"] = data
    else:
        errori.append("Data del commit non leggibile.")
    tag = esegui([*git, "tag", "--points-at", commit])
    if tag is None:
        errori.append("Tag del repository non leggibili.")
        return dati
    release = [t for t in tag.split() if re.fullmatch(r"v\d+\.\d+\.\d+", t, re.ASCII)]
    if release:
        dati["versione"] = max(release, key=lambda t: _ordine(t[1:]))
    return dati


def _tema_da_uv(testo: str) -> object:
    # Espressioni regolari e non tomllib, che manca in Python 3.10
    for blocco in re.split(r"(?m)^\[\[package\]\][ \t]*$", testo):
        if re.search(rf'(?m)^name = "{PACCHETTO_PYTHON}"[ \t]*$', blocco):
            versione = re.search(r'(?m)^version = "([^"]*)"', blocco)
            return versione.group(1) if versione else ""
    return None


def _tema_da_lock_npm(testo: str) -> object:
    voce = json.loads(testo).get("packages", {}).get(f"node_modules/{PACCHETTO_NPM}")
    return None if voce is None else voce.get("version", "")


def _tema_da_package_json(testo: str) -> object:
    richiesta = json.loads(testo).get("dependencies", {}).get(PACCHETTO_NPM)
    # Solo una versione esatta: «^3.0.0» non dice quale è installata
    if isinstance(richiesta, str) and re.fullmatch(r"\d+\.\d+\.\d+(-[0-9A-Za-z.-]+)?", richiesta):
        return richiesta
    return None


def leggi_tema(cartella: Path, errori: list[str]) -> str | None:
    """La versione del tema com'è scritta nel primo file che la dice; None se non c'è tema."""
    fonti = (
        ("uv.lock", _tema_da_uv),
        ("frontend/package-lock.json", _tema_da_lock_npm),
        ("package-lock.json", _tema_da_lock_npm),
        ("frontend/package.json", _tema_da_package_json),
    )
    for nome, lettore in fonti:
        try:
            versione = lettore((cartella / nome).read_text(encoding="utf-8"))
        except FileNotFoundError:
            continue
        except Exception:
            errori.append(f"Tema: {nome} non leggibile.")
            continue
        if versione is None:
            continue
        if isinstance(versione, str) and re.fullmatch(r"\d[0-9A-Za-z.+-]{0,39}", versione):
            return versione
        errori.append(f"Tema: versione non riconosciuta in {nome}.")
        return None
    return None


def versioni_contenitori(uscita: str) -> dict[str, str]:
    """Dall'output di MODELLO agli applicativi; se sono diverse vince la più vecchia."""
    contenitori: list[dict[str, Any]] = []
    for riga in uscita.splitlines():
        tipo, _, valore = riga.partition(" ")
        if tipo == "contenitore":
            contenitori.append({"immagine": "", "etichetta": "", "variabili": []})
        elif contenitori and tipo in ("immagine", "etichetta"):
            contenitori[-1][tipo] = json.loads(valore)
        elif contenitori and tipo == "variabile":
            contenitori[-1]["variabili"].append(json.loads(valore))

    trovate: dict[str, str] = {}

    def aggiungi(applicativo: str, testo: object) -> None:
        versione = numero_versione(testo)
        if versione and (
            applicativo not in trovate or _ordine(versione) < _ordine(trovate[applicativo])
        ):
            trovate[applicativo] = versione

    for contenitore in contenitori:
        if IMMAGINE_AUTHENTIK in str(contenitore["immagine"]):
            # Le altre variabili di Authentik descrivono il suo interno, non il server
            aggiungi("authentik", contenitore["etichetta"])
            continue
        for voce in contenitore["variabili"]:
            nome, _, valore = str(voce).partition("=")
            if nome in VARIABILI:
                aggiungi(VARIABILI[nome], valore)
    return {nome: trovate[nome] for nome in APPLICATIVI if nome in trovate}


def leggi_applicativi(cartella: Path, errori: list[str]) -> dict[str, str] | None:
    filtro = f"label=com.docker.compose.project.working_dir={cartella}"
    elenco = esegui(["docker", "ps", "--quiet", "--no-trunc", "--filter", filtro])
    if elenco is None:
        errori.append("Docker non risponde: container non letti.")
        return None
    identificativi = elenco.split()
    if not identificativi:
        errori.append("Nessun container acceso.")
        return None
    uscita = esegui(["docker", "inspect", "--format", MODELLO, *identificativi])
    if uscita is None:
        errori.append("Docker non riesce a descrivere i container.")
        return None
    return versioni_contenitori(uscita) or None


def _cartella_backup(cartella: Path) -> Path:
    """BACKUP_DIR della piattaforma: di .env si guarda solo quella riga."""
    valore = ""
    try:
        with open(cartella / ".env", encoding="utf-8", errors="replace") as f:
            for riga in f:
                if riga.startswith("BACKUP_DIR="):
                    valore = riga[len("BACKUP_DIR=") :].strip().strip("\"'")
    except FileNotFoundError:
        pass
    # Un percorso assoluto sostituisce la cartella della piattaforma
    return cartella / (valore or "backups")


def leggi_backup(cartella: Path, errori: list[str]) -> dict[str, Any] | None:
    try:
        destinazione = _cartella_backup(cartella)
    except OSError:
        errori.append("File .env non leggibile: cartella dei backup sconosciuta.")
        return None
    archivi: list[os.stat_result] = []
    try:
        with os.scandir(destinazione) as voci:
            for voce in voci:
                # I nomi con il punto davanti sono archivi ancora in scrittura
                if not voce.name.startswith(".") and re.fullmatch(
                    r".*-\d{8}-\d{6}\.tar\.gz", voce.name, re.ASCII
                ):
                    # La rotazione può cancellare un archivio mentre lo si legge
                    with contextlib.suppress(FileNotFoundError):
                        if voce.is_file():
                            archivi.append(voce.stat())
    except FileNotFoundError:
        pass
    except OSError:
        errori.append("Cartella dei backup non leggibile.")
        return None
    if not archivi:
        errori.append("Nessun archivio di backup.")
        return None
    ultimo = max(archivi, key=lambda s: s.st_mtime)
    return {"quando": _iso(ultimo.st_mtime), "byte": ultimo.st_size}


def _iso(istante: float) -> str:
    return datetime.fromtimestamp(istante).astimezone().isoformat(timespec="seconds")


def leggi_piattaforma(cartella: Path) -> dict[str, Any]:
    errori: list[str] = []
    dati: dict[str, Any] = {
        "versione": None,
        "commit": None,
        "commit_del": None,
        "tema": None,
        "applicativi": None,
        "backup": None,
        "errori": errori,
    }
    try:
        if not cartella.is_dir():
            errori.append("Cartella della piattaforma non trovata.")
            return dati
    except OSError:
        errori.append("Cartella della piattaforma non leggibile.")
        return dati
    # Una parte che va storta in modo imprevisto non toglie le altre
    try:
        dati.update(leggi_git(cartella, errori))
    except Exception:
        errori.append("Lettura di git non riuscita.")
    try:
        dati["tema"] = leggi_tema(cartella, errori)
    except Exception:
        errori.append("Lettura del tema non riuscita.")
    try:
        dati["applicativi"] = leggi_applicativi(cartella, errori)
    except Exception:
        errori.append("Lettura dei container non riuscita.")
    try:
        dati["backup"] = leggi_backup(cartella, errori)
    except Exception:
        errori.append("Lettura dei backup non riuscita.")
    return dati


def leggi_elenco(conf: Path) -> list[tuple[str, Path]]:
    elenco: list[tuple[str, Path]] = []
    for numero, riga in enumerate(conf.read_text(encoding="utf-8").splitlines(), start=1):
        riga = riga.strip()
        if not riga or riga.startswith("#"):
            continue
        codice, separatore, cartella = (parte.strip() for parte in riga.partition("|"))
        if not separatore or not re.fullmatch(r"[a-z0-9_-]+", codice) or cartella[:1] != "/":
            print(f"Riga {numero} di {conf} non valida: ignorata.", file=sys.stderr)
            continue
        # Path toglie la barra finale: l'etichetta dei container è senza
        elenco.append((codice, Path(cartella)))
    return elenco


def scrivi(destinazione: Path, testo: str) -> None:
    """Scrittura atomica: Timone non vede mai un file a metà."""
    destinazione.parent.mkdir(parents=True, exist_ok=True)
    descrittore, provvisorio = tempfile.mkstemp(dir=destinazione.parent, prefix=".stato-")
    try:
        with os.fdopen(descrittore, "w", encoding="utf-8") as f:
            f.write(testo)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(provvisorio, 0o644)
        os.replace(provvisorio, destinazione)
    finally:
        # Dopo os.replace non c'è più; resta solo se qualcosa è andato storto
        with contextlib.suppress(FileNotFoundError):
            os.unlink(provvisorio)


def main(argomenti: list[str] | None = None) -> int:
    opzioni = argparse.ArgumentParser(description="Versioni delle piattaforme del server.")
    opzioni.add_argument("--conf", type=Path, default=CONF, help="elenco delle piattaforme")
    opzioni.add_argument("--uscita", type=Path, default=USCITA, help="file da scrivere")
    opzioni.add_argument("--mostra", action="store_true", help="stampa senza scrivere")
    scelte = opzioni.parse_args(argomenti)
    try:
        elenco = leggi_elenco(scelte.conf)
    except (OSError, UnicodeError):
        # Il file di prima resta: la sua data dice che è vecchio
        print(f"Non riesco a leggere l'elenco {scelte.conf}.", file=sys.stderr)
        return 1
    stato = {
        "formato": 1,
        "letto_il": _iso(datetime.now().timestamp()),
        "piattaforme": {codice: leggi_piattaforma(cartella) for codice, cartella in elenco},
    }
    testo = json.dumps(stato, ensure_ascii=False, indent=2) + "\n"
    if scelte.mostra:
        print(testo, end="")
        return 0
    try:
        scrivi(scelte.uscita, testo)
    except OSError:
        print(f"Non riesco a scrivere {scelte.uscita}.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
