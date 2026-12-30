"""Calcolo del bilancio (D-43): tutto in centesimi interi, senza scrivere nulla."""

from dataclasses import dataclass, field

from timone.eventi.models import Evento

from .models import Bilancio, EntrataBilancio, FondoGestione
from .voci import (
    ALTRE,
    PARTECIPANTI,
    PERIODI,
    VOCI_STAFF,
    Causale,
    DefinizioneEntrata,
    Fase,
    Voce,
    causali_del,
    entrate,
)


@dataclass(frozen=True)
class RigaEntrata:
    definizione: DefinizioneEntrata
    numero: int = 0
    quota: int = 0
    conto: str = ""
    descrizione: str = ""
    cassa: int = 0
    banca: int = 0

    @property
    def totale(self) -> int:
        return self.cassa + self.banca


@dataclass(frozen=True)
class RigaUscita:
    causale: Causale
    cassa: int = 0
    banca: int = 0

    @property
    def totale(self) -> int:
        return self.cassa + self.banca


@dataclass
class Quadro:
    """I totali di una fase."""

    variante: str
    fase: str
    entrate: list[RigaEntrata] = field(default_factory=list)
    uscite: list[RigaUscita] = field(default_factory=list)

    @property
    def entrate_cassa(self) -> int:
        return sum(r.cassa for r in self.entrate)

    @property
    def entrate_banca(self) -> int:
        return sum(r.banca for r in self.entrate)

    @property
    def uscite_cassa(self) -> int:
        return sum(r.cassa for r in self.uscite)

    @property
    def uscite_banca(self) -> int:
        return sum(r.banca for r in self.uscite)

    @property
    def totale_entrate(self) -> int:
        return self.entrate_cassa + self.entrate_banca

    @property
    def totale_uscite(self) -> int:
        return self.uscite_cassa + self.uscite_banca

    @property
    def saldo(self) -> int:
        return self.totale_entrate - self.totale_uscite

    @property
    def partecipanti(self) -> int:
        """Come nel modello: in Formazione Capi contano solo le quote di partecipazione al campo."""
        voci = PARTECIPANTI if self.variante == "METODO" else (Voce.CAMPO,)
        return sum(r.numero for r in self.entrate if r.definizione.voce in voci)

    @property
    def staff(self) -> int:
        return sum(r.numero for r in self.entrate if r.definizione.voce in VOCI_STAFF)

    def entrata(self, voce: str) -> RigaEntrata | None:
        return next((r for r in self.entrate if r.definizione.voce == voce), None)

    def uscita(self, causale: str) -> RigaUscita:
        return next(r for r in self.uscite if r.causale == causale)

    def uscite_per_periodo(self) -> list[tuple[str, list[RigaUscita]]]:
        return [(titolo, [self.uscita(c) for c in causali_del(p)]) for p, titolo, _ in PERIODI]

    @property
    def altre_entrate(self) -> int:
        return sum(r.totale for r in self.entrate if r.definizione.voce in ALTRE)


def variante_di(bilancio: Bilancio) -> str:
    """Quella fissata all'invio; altrimenti quella del preventivo inviato, poi quella del tipo."""
    if bilancio.variante:
        return bilancio.variante
    if bilancio.fase == Fase.CONSUNTIVO:
        for altro in bilancio.evento.bilanci.all():  # type: ignore[attr-defined]
            if altro.fase == Fase.PREVENTIVO and altro.variante:
                return altro.variante
    # Senza tipo si mostra l'Area Metodo; per inviare il tipo è obbligatorio
    tipo = bilancio.evento.tipo
    return tipo.variante if tipo else "METODO"


def fondo_proposto(evento: Evento) -> int:
    """Dalla tabella per anno scout e tipo: si cerca proprio quel tipo, senza posizioni di colonna
    (nel foglio 8 del modello nazionale CFM E/G legge il valore di CFM L/C)."""
    if not evento.tipo_id or not evento.anno:
        return 0
    riga = FondoGestione.objects.filter(tipo=evento.tipo_id, anno_scout=evento.anno).first()
    return riga.importo_cent if riga else 0


def quadro(bilancio: Bilancio) -> Quadro:
    variante = variante_di(bilancio)
    salvate: dict[str, EntrataBilancio] = {e.voce: e for e in bilancio.entrate.all()}  # type: ignore[attr-defined]
    esito = Quadro(variante, bilancio.fase)
    for definizione in entrate(variante, bilancio.fase):
        riga = salvate.get(definizione.voce)
        if riga is None:
            fondo = fondo_proposto(bilancio.evento) if definizione.voce == Voce.FONDO else 0
            esito.entrate.append(RigaEntrata(definizione, cassa=fondo))
            continue
        cassa, banca = riga.importi
        esito.entrate.append(
            RigaEntrata(
                definizione,
                riga.numero if definizione.a_quota else 0,
                riga.quota_cent if definizione.a_quota else 0,
                riga.conto,
                riga.descrizione,
                cassa,
                banca,
            )
        )
    somme: dict[tuple[str, str], int] = {}
    for uscita in bilancio.righe.all():  # type: ignore[attr-defined]
        chiave = (uscita.causale, uscita.conto)
        somme[chiave] = somme.get(chiave, 0) + uscita.importo_cent
    esito.uscite = [
        RigaUscita(c, somme.get((c.value, "C"), 0), somme.get((c.value, "B"), 0)) for c in Causale
    ]
    return esito
