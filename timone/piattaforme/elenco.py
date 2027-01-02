"""Le piattaforme del quadro (D-81). Solo quelle regionali del registro delle linee guida."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Piattaforma:
    codice: str  # lo stesso di scripts/piattaforme.conf
    nome: str
    repo: str
    # "release": ultima release; "tag": ultimo tag di versione; "commit": il server segue `main`; "pacchetto": non sta sul server
    segue: str = "release"
    aggiornamenti: str = ""  # pagina Aggiornamenti: indirizzo, o nome di una pagina di Timone
    cartella: str = ""  # solo per chi si aggiorna dal terminale

    @property
    def comando(self) -> str:
        return f"cd {self.cartella} && scripts/aggiorna.sh" if self.cartella else ""

    @property
    def sul_server(self) -> bool:
        return self.segue != "pacchetto"


PIATTAFORME = (
    Piattaforma("timone", "Timone", "timone", aggiornamenti="core:aggiornamenti"),
    Piattaforma(
        "tana",
        "Tana",
        "prenotazionebase",
        aggiornamenti="https://baseaiello.agescicampania.net/gestione/aggiornamenti/",
    ),
    Piattaforma(
        "plancia",
        "Plancia",
        "plancia",
        aggiornamenti="https://plancia.agescicampania.net/impostazioni/aggiornamenti",
    ),
    Piattaforma("sestante", "Sestante", "sestante", "commit", cartella="/opt/sestante"),
    Piattaforma(
        "frontend",
        "Frontend web",
        "agesci-campania-web-frontend",
        "tag",
        cartella="/opt/agesci-campania-web-frontend",
    ),
    Piattaforma("tema", "Tema AGESCI", "django-agesci-campania-theme", "pacchetto"),
)
PER_CODICE = {p.codice: p for p in PIATTAFORME}

APPLICATIVI = {
    "caddy": "Caddy",
    "authentik": "Authentik",
    "postgresql": "PostgreSQL",
    "redis": "Redis",
    "nginx": "nginx",
    "python": "Python",
}
