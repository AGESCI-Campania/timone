"""Un OneSignal in memoria, dietro `httpx.MockTransport`: si prova anche il client vero.

Nel dubbio si comporta nel modo peggiore: creare un utente con un indirizzo già noto lo reiscrive
(D-52). Le prove controllano che non succeda mai.
"""

import csv
import gzip
import io
import json
import uuid
from dataclasses import dataclass, field

import httpx


@dataclass
class Persona:
    email: str
    external_id: str = ""
    disiscritta: bool = False
    tags: dict = field(default_factory=dict)
    onesignal_id: str = field(default_factory=lambda: str(uuid.uuid4()))


def csv_gz(colonne, righe):
    testo = io.StringIO()
    scrittore = csv.writer(testo)
    scrittore.writerow(colonne)
    scrittore.writerows(righe)
    return gzip.compress(testo.getvalue().encode())


class OneSignalFinto:
    COLONNE = [
        "id",
        "identifier",
        "device_type",
        "tags",
        "invalid_identifier",
        "external_id",
        "onesignal_id",
        "unsubscribed_at",
        "notification_types",
    ]

    def __init__(self):
        self.persone: list[Persona] = []
        self.segmenti: list[dict] = []
        self.messaggi: list[dict] = []
        self.eventi: dict[str, bytes | int] = {}
        self.richieste: list[tuple[str, str, dict]] = []
        self.chiavi: set[str] = set()
        self.guasti: dict[tuple[str, str], list] = {}  # (metodo, fine del percorso) -> risposte
        self.reiscritte: list[str] = []
        self.file = b""
        self.trasporto = httpx.MockTransport(self.rispondi)

    # --- Aiuti per le prove ---

    def aggiungi(self, email, **campi):
        persona = Persona(email, **campi)
        self.persone.append(persona)
        return persona

    def di(self, email):
        return next((p for p in self.persone if p.email == email), None)

    def fatte(self, metodo, fine=""):
        return [c for m, p, c in self.richieste if m == metodo and p.endswith(fine)]

    @property
    def scritture(self):
        """Tutto ciò che cambia qualcosa: gli export no."""
        return [r for r in self.richieste if r[0] != "GET" and "export" not in r[1]]

    # --- Il servizio ---

    def rispondi(self, richiesta):
        if richiesta.url.host == "file.example.org":
            assert "Authorization" not in richiesta.headers
            return httpx.Response(200, content=self.file)
        assert richiesta.url.host == "api.onesignal.com"
        self.chiavi.add(richiesta.headers["Authorization"])
        corpo = json.loads(richiesta.content) if richiesta.content else {}
        percorso = richiesta.url.path
        self.richieste.append((richiesta.method, percorso, corpo))
        for (metodo, fine), risposte in self.guasti.items():
            if metodo == richiesta.method and percorso.endswith(fine) and risposte:
                guasto = risposte.pop(0)
                if guasto == "arrivata ma senza risposta":
                    self._esegui(richiesta, percorso, corpo)
                    raise httpx.ReadTimeout("tempo scaduto")
                if isinstance(guasto, Exception):
                    raise guasto
                return guasto
        return self._esegui(richiesta, percorso, corpo)

    def _file(self, contenuto):
        self.file = contenuto
        return httpx.Response(200, json={"csv_file_url": "https://file.example.org/x.csv.gz"})

    def _esegui(self, richiesta, percorso, corpo):
        metodo, parti = richiesta.method, percorso.strip("/").split("/")
        if percorso == "/players/csv_export":
            return self._file(self.elenco())
        if parti[-1] == "export_events":
            contenuto = self.eventi.get(parti[1], 404)
            if isinstance(contenuto, int):
                return httpx.Response(contenuto, json={})
            return self._file(contenuto)
        if percorso == "/notifications":
            da = int(richiesta.url.params["offset"])
            return httpx.Response(200, json={"notifications": self.messaggi[da : da + 50]})
        if parti[2] == "users":
            return self._utenti(metodo, parti[3:], corpo)
        return self._segmenti(metodo, parti[3:], corpo)

    def elenco(self):
        return csv_gz(
            self.COLONNE,
            [
                (
                    f"sub-{n}",
                    p.email,
                    "11",
                    json.dumps(p.tags),
                    "t" if p.disiscritta else "f",
                    p.external_id,
                    p.onesignal_id,
                    "",
                    "-31" if p.disiscritta else "1",
                )
                for n, p in enumerate(self.persone)
            ],
        )

    def _utenti(self, metodo, resto, corpo):
        if metodo == "POST":
            email = corpo["subscriptions"][0]["token"]
            persona = self.di(email)
            if persona is not None:
                self.reiscritte.append(email)
                persona.disiscritta = False
                return httpx.Response(202, json={})
            self.aggiungi(
                email,
                external_id=corpo["identity"]["external_id"],
                tags=dict(corpo["properties"]["tags"]),
            )
            return httpx.Response(200, json={"identity": {}})
        _, alias, valore, *altro = resto
        persona = next((p for p in self.persone if getattr(p, alias) == valore), None)
        if persona is None:
            return httpx.Response(404, json={})
        if metodo == "DELETE":
            self.persone.remove(persona)
            return httpx.Response(202, json={})
        if altro == ["identity"]:
            persona.external_id = corpo["identity"]["external_id"]
            return httpx.Response(200, json={})
        for nome, valore in corpo["properties"]["tags"].items():
            persona.tags.pop(nome, None)
            if valore:
                persona.tags[nome] = valore
        return httpx.Response(202, json={})

    def _segmenti(self, metodo, resto, corpo):
        if metodo == "GET":
            return httpx.Response(200, json={"segments": self.segmenti})
        if metodo == "POST":
            nuovo = {"id": str(uuid.uuid4()), "is_active": True, **corpo}
            self.segmenti.append(nuovo)
            return httpx.Response(201, json={"success": True, "id": nuovo["id"]})
        segmento = next((s for s in self.segmenti if s["id"] == resto[0]), None)
        if segmento is None:
            return httpx.Response(404, json={"success": False})
        if metodo == "DELETE":
            self.segmenti.remove(segmento)
        else:
            segmento.update(corpo)
        return httpx.Response(200, json={"success": True})
