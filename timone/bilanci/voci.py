"""Voci del modello nazionale di bilancio 3.03 (D-40). Sono fisse: non stanno nel database."""

from dataclasses import dataclass

from django.db import models

from timone.eventi.models import TipoEvento

METODO, FOCA = TipoEvento.Variante.METODO, TipoEvento.Variante.FOCA


class Fase(models.TextChoices):
    PREVENTIVO = "PREVENTIVO", "Preventivo"
    CONSUNTIVO = "CONSUNTIVO", "Consuntivo"


class Conto(models.TextChoices):
    CASSA = "C", "Cassa"
    BANCA = "B", "Banca"


class Voce(models.TextChoices):
    """Righe delle entrate. Le stesse chiavi valgono per le due varianti."""

    FONDO = "FONDO", "Fondo gestione"
    BUONACACCIA = "BUONACACCIA", "Quote iscrizioni su BuonaCaccia"
    BUONACACCIA_2 = "BUONACACCIA_2", "Altre quote iscrizioni su BuonaCaccia"
    CAMPO = "CAMPO", "Quote partecipazione al campo"
    STAFF = "STAFF", "Quote staff"
    STAFF_LOGISTICO = "STAFF_LOGISTICO", "Quote staff logistico"
    ALTRE_1 = "ALTRE_1", "Altre entrate"
    ALTRE_2 = "ALTRE_2", "Altre entrate (seconda voce)"


PARTECIPANTI = (Voce.BUONACACCIA, Voce.BUONACACCIA_2, Voce.CAMPO)
VOCI_STAFF = (Voce.STAFF, Voce.STAFF_LOGISTICO)
A_QUOTA = (*PARTECIPANTI, *VOCI_STAFF)
ALTRE = (Voce.ALTRE_1, Voce.ALTRE_2)


@dataclass(frozen=True)
class DefinizioneEntrata:
    voce: Voce
    causale: str
    etichetta: str
    fasi: tuple[Fase, ...] = (Fase.PREVENTIVO, Fase.CONSUNTIVO)

    @property
    def a_quota(self) -> bool:
        return self.voce in A_QUOTA

    @property
    def altra(self) -> bool:
        return self.voce in ALTRE


_D = DefinizioneEntrata
ENTRATE: dict[str, tuple[DefinizioneEntrata, ...]] = {
    METODO: (
        _D(Voce.FONDO, "A1", "Fondo gestione dal Comitato regionale o nazionale"),
        _D(Voce.BUONACACCIA, "A2", "Quote iscrizioni su BuonaCaccia"),
        _D(Voce.BUONACACCIA_2, "A2", "Altre quote iscrizioni su BuonaCaccia"),
        _D(Voce.CAMPO, "A2", "Quote partecipazione al campo"),
        _D(Voce.STAFF, "A3", "Quote staff educativo"),
        _D(Voce.STAFF_LOGISTICO, "A3", "Quote staff logistico"),
        _D(Voce.ALTRE_1, "A4", "Altre entrate"),
        _D(Voce.ALTRE_2, "A5", "Altre entrate (seconda voce)"),
    ),
    # Nei campi di formazione le iscrizioni su BuonaCaccia non sono un'entrata del campo: nel
    # modello la riga è annerita. Resta «Altre quote», solo a consuntivo.
    FOCA: (
        _D(Voce.FONDO, "A1", "Fondo gestione dal Comitato regionale o nazionale"),
        _D(
            Voce.BUONACACCIA_2,
            "A2",
            "Altre quote iscrizioni su BuonaCaccia",
            (Fase.CONSUNTIVO,),
        ),
        _D(Voce.CAMPO, "A2", "Quote partecipazione al campo (allievi)"),
        _D(Voce.STAFF, "A3", "Quote staff formativo"),
        _D(Voce.STAFF_LOGISTICO, "A4", "Quote staff logistico"),
        _D(Voce.ALTRE_1, "A5", "Altre entrate"),
        _D(Voce.ALTRE_2, "A6", "Altre entrate (seconda voce)"),
    ),
}


def entrate(variante: str, fase: str) -> list[DefinizioneEntrata]:
    return [d for d in ENTRATE[variante] if fase in d.fasi]


class Causale(models.TextChoices):
    B11 = "B11", "Accantonamento"
    B12 = "B12", "Viaggi staff"
    B13 = "B13", "Viveri"
    B21 = "B21", "Accantonamento"
    B22 = "B22", "Spostamenti e trasporti"
    B23 = "B23", "Viveri"
    B24 = "B24", "Cancelleria e stampati"
    B25 = "B25", "Viaggi staff"
    B26 = "B26", "Materiale vario (dettagliare)"
    B27 = "B27", "Relatori"
    B28 = "B28", "Varie"
    B31 = "B31", "Accantonamento"
    B32 = "B32", "Viaggi staff"
    B33 = "B33", "Viveri"


PERIODI = (
    ("1", "Prima del campo", "PREP. CAMPO"),
    ("2", "Durante il campo", "CAMPO"),
    ("3", "Dopo il campo", "VERIFICA POST-CAMPO"),
)


def causali_del(periodo: str) -> list[Causale]:
    return [c for c in Causale if c.value[1] == periodo]


def scelte_causale() -> list[tuple[str, list[tuple[str, str]]]]:
    """Per il menù a discesa, raggruppate per periodo."""
    return [
        (titolo, [(c.value, f"{c.label} ({c.value})") for c in causali_del(p)])
        for p, titolo, _ in PERIODI
    ]


def descrizione_causale(causale: str) -> str:
    periodo = next(titolo for p, titolo, _ in PERIODI if p == causale[1])
    return f"{periodo}: {Causale(causale).label.lower()}"
