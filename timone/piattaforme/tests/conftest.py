"""Stato inventato del server e delle fonti pubbliche: nessuna chiamata reale."""

import datetime
import json

import pytest
from django.utils import timezone

from timone.piattaforme.models import Controllo

APPLICATIVI = {"nginx": "1.30.9", "python": "3.14.11", "postgresql": "18.7"}
SERIE = {
    "nginx": [{"serie": "1.30", "ultima": "1.30.9", "fine": ""}],
    "python": [{"serie": "3.14", "ultima": "3.14.11", "fine": "2099-10-31"}],
    "postgresql": [
        {"serie": "19", "ultima": "19.0", "fine": "2099-11-19"},
        {"serie": "18", "ultima": "18.7", "fine": "2099-11-14"},
    ],
    "redis": [{"serie": "8.8", "ultima": "8.8.6", "fine": ""}],
    "caddy": [{"serie": "2", "ultima": "2.11.9", "fine": ""}],
    "authentik": [
        {"serie": "2026.11", "ultima": "2026.11.1", "fine": ""},
        {"serie": "2026.8", "ultima": "2026.8.7", "fine": ""},
    ],
}
REPO = {
    "timone": "timone",
    "tana": "prenotazionebase",
    "plancia": "plancia",
    "sestante": "sestante",
    "frontend": "agesci-campania-web-frontend",
    "tema": "django-agesci-campania-theme",
}


@pytest.fixture
def server(settings, tmp_path):
    """server(timone={"versione": "v1.0.0"}, ore=30) -> riscrive il file del server. Di base è tutto
    aggiornato; `ore` è l'età della lettura."""
    settings.STATO_PIATTAFORME_FILE = tmp_path / "stato.json"
    settings.AGGIORNAMENTI_DIR = tmp_path

    def scrivi(ore=0, **cambi):
        adesso = timezone.now()
        piattaforme = {}
        for codice in ("timone", "tana", "plancia", "sestante", "frontend"):
            piattaforme[codice] = {
                "versione": None if codice == "sestante" else "v2.0.0",
                "commit": "a" * 40,
                "commit_del": "2027-01-01T10:00:00+01:00",
                "tema": "3.0.0a11" if codice == "timone" else None,
                "applicativi": dict(APPLICATIVI),
                "backup": {"quando": (adesso - datetime.timedelta(hours=5)).isoformat(), "byte": 9},
                "errori": [],
                **cambi.get(codice, {}),
            }
        dati = {
            "formato": 1,
            "letto_il": (adesso - datetime.timedelta(hours=ore)).isoformat(),
            "piattaforme": piattaforme,
        }
        settings.STATO_PIATTAFORME_FILE.write_text(json.dumps(dati))

    scrivi()
    return scrivi


@pytest.fixture
def pubblicate(db):
    """pubblicate(timone={"versione": "v2.1.0"}) -> riscrive le ultime versioni pubblicate."""

    def scrivi(giorni=0, **cambi):
        adesso = timezone.now() - datetime.timedelta(days=giorni)
        dati = {c: {"versione": "v2.0.0", "del": "2026-12-20T10:00:00Z"} for c in REPO}
        dati["sestante"] = {"commit": "a" * 40, "del": "2027-01-01T10:00:00+01:00"}
        dati["tema"] = {"versione": "3.0.0a11"}
        dati["linee-guida"] = {
            "versione": "v2.5",
            "dichiarate": dict.fromkeys(REPO.values(), "v2.5"),
        }
        dati.update(SERIE)
        dati.update(cambi)
        fonti = {c: {"dati": d, "letta_il": adesso.isoformat()} for c, d in dati.items()}
        Controllo.objects.update_or_create(pk=1, defaults={"fonti": fonti})

    scrivi()
    return scrivi
