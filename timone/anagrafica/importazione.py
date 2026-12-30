"""Import dell'anagrafica (D-10): anteprima, conferma, annullamento.

Il piano si ricalcola ogni volta da file e database. L'anteprima mostra il piano e la sua
impronta; la conferma lo rifà e, se l'impronta è diversa, non scrive niente. Così vale solo
quello che la segreteria ha visto.
"""

import datetime
import hashlib
import logging
import uuid
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, fields
from typing import Any

from django.core.files.base import ContentFile
from django.db import IntegrityError, transaction
from django.db.models import Max
from django.utils import timezone

from timone.core.anno import anno_scout
from timone.core.storico import registra
from timone.organizzazione.models import AliasZona, Gruppo, Zona, normalizza

from .blocco import blocca_anagrafica
from .doppioni import cerca_doppioni
from .lettore import Anomalia, Lettura, Riga, leggi
from .models import Capo, Censimento, CodiceSocio, ImportAnagrafica, Incarico

log = logging.getLogger("timone.anagrafica")

GIORNI_FILE = 30  # A-08
GIORNI_ANTEPRIMA_RAGAZZI = 1  # anteprima dimenticata di un file con dati di ragazzi
DIMENSIONE_MASSIMA = 19 * 1024 * 1024  # l'nginx interno ferma le richieste oltre i 20 MB

Stato = ImportAnagrafica.Stato


@dataclass(frozen=True)
class EsitoImport:
    """Ciò che ricevono le funzioni di DOPO_IMPORT."""

    import_id: int
    anno: int
    capi_presenti: frozenset[int]
    capi_disattivati: frozenset[int]


# Gli altri moduli aggiungono qui le loro funzioni da `ready()`. Girano dopo la conferma della
# transazione; un errore si registra nel log e non ferma le altre.
DOPO_IMPORT: list[Callable[[EsitoImport], object]] = []


class ImportNonPossibile(Exception):
    """Il messaggio è per l'utente."""


class PianoCambiato(ImportNonPossibile):
    pass


# --- Piano ------------------------------------------------------------------------------------

CAMPI_CAPO = {
    "nome": "nome",
    "cognome": "cognome",
    "sesso": "sesso",
    "data_nascita": "data di nascita",
    "codice_fiscale": "codice fiscale",
    "email": "email",
    "cellulare": "cellulare",
}
CAMPI_CENSIMENTO = (
    "stato",
    "consenso_2a",
    "consenso_2b",
    "consenso_2c",
    "consenso_riviste",
)


@dataclass(frozen=True)
class GruppoNuovo:
    ordinale: str
    nome: str
    tipo: str
    zona: str  # chiave della zona


@dataclass(frozen=True)
class GruppoCambiato:
    gruppo: int
    ordinale: str
    nome_prima: str
    nome_dopo: str
    zona_prima: str
    zona_dopo: str
    zona: str  # chiave della zona nuova


@dataclass(frozen=True)
class Voce:
    """Che cosa fa una riga del file."""

    riga: Riga
    capo: int | None  # None = persona mai vista
    codice: int | None
    aggiorna: bool  # falso se di quella persona ci sono già dati più recenti
    attiva: bool
    campi_cambiati: tuple[str, ...]
    censimento: str  # NUOVO, CAMBIATO o UGUALE


@dataclass(frozen=True)
class Persona:
    capo: int
    nome: str
    codice: str
    gruppo: str = ""
    con_incarico: bool = False


@dataclass(frozen=True)
class Piano:
    anno: int
    zone_nuove: tuple[tuple[str, str], ...]  # (chiave, nome)
    gruppi_nuovi: tuple[GruppoNuovo, ...]
    gruppi_cambiati: tuple[GruppoCambiato, ...]
    voci: tuple[Voce, ...]
    codici_validi: tuple[tuple[int, str], ...]  # (capo, nuovo codice valido)
    disattivati: tuple[Persona, ...]
    zone_coperte: tuple[str, ...]
    zone_superate: tuple[str, ...]  # nel database hanno già un anno più recente
    gruppi_assenti: tuple[str, ...]
    avvisi: tuple[str, ...]
    anomalie: tuple[Anomalia, ...]
    ragazzi: int

    @property
    def impronta(self) -> str:
        return hashlib.sha256(repr(self).encode()).hexdigest()

    @property
    def nuovi(self) -> list[Voce]:
        return [v for v in self.voci if v.capo is None]

    @property
    def aggiornati(self) -> list[Voce]:
        return [v for v in self.voci if v.capo is not None and v.campi_cambiati]

    @property
    def riattivati(self) -> list[Voce]:
        return [v for v in self.voci if v.capo is not None and v.attiva]

    @property
    def numeri(self) -> dict[str, int]:
        """Per il riepilogo salvato: solo numeri."""
        return {
            "righe": len(self.voci),
            "nuovi": len(self.nuovi),
            "aggiornati": len(self.aggiornati),
            "riattivati": len(self.riattivati),
            "disattivati": len(self.disattivati),
            "censimenti_nuovi": sum(v.censimento == "NUOVO" for v in self.voci),
            "censimenti_cambiati": sum(v.censimento == "CAMBIATO" for v in self.voci),
            "zone_nuove": len(self.zone_nuove),
            "gruppi_nuovi": len(self.gruppi_nuovi),
            "gruppi_cambiati": len(self.gruppi_cambiati),
            "anomalie": len(self.anomalie),
            "righe_escluse": sum(a.esclusa for a in self.anomalie),
        }


class _Struttura:
    """Zone e gruppi del file confrontati con quelli conosciuti.

    La chiave di una zona è l'identificativo, `+NOME` se non esiste ancora, vuota per il
    Comitato regionale.
    """

    def __init__(self, lettura: Lettura) -> None:
        self.nomi = {str(z.pk): z.nome for z in Zona.objects.all()}
        self.nomi[""] = "Comitato regionale"
        self._conosciute = {
            normalizza(nome): chiave for chiave, nome in self.nomi.items() if chiave
        }
        self._conosciute |= {
            nome: str(zona) for nome, zona in AliasZona.objects.values_list("nome", "zona_id")
        }
        self.gruppi = {g.ordinale: g for g in Gruppo.objects.all()}
        # Anno più recente dei dati di ogni gruppo: un file più vecchio non lo modifica
        self.anni: dict[int, int] = dict(
            Censimento.objects.order_by()
            .values_list("gruppo_id")
            .annotate(ultimo=Max("anno_scout"))
            .values_list("gruppo_id", "ultimo")
        )
        self.zone_nuove: dict[str, str] = {}
        self.gruppi_nuovi: list[GruppoNuovo] = []
        self.gruppi_cambiati: list[GruppoCambiato] = []
        self.zona_del_gruppo: dict[str, str] = {
            o: str(g.zona_id or "") for o, g in self.gruppi.items()
        }
        self.presenti: set[str] = set()
        for riga in lettura.righe:
            if riga.ordinale not in self.presenti:
                self.presenti.add(riga.ordinale)
                self._gruppo(riga, lettura.anno)
        self.zone_presenti = {self.zona_del_gruppo[o] for o in self.presenti}
        self.anno_zona: dict[str, int] = defaultdict(int)
        for ordinale, gruppo in self.gruppi.items():
            zona = self.zona_del_gruppo[ordinale]
            self.anno_zona[zona] = max(self.anno_zona[zona], self.anni.get(gruppo.pk, 0))

    def _zona(self, nome: str) -> str:
        if not nome:
            return ""
        chiave = self._conosciute.get(normalizza(nome))
        if chiave is None:
            chiave = "+" + normalizza(nome)
            self.zone_nuove.setdefault(chiave, nome)
            self.nomi.setdefault(chiave, nome)
        return chiave

    def _gruppo(self, riga: Riga, anno: int) -> None:
        gruppo = self.gruppi.get(riga.ordinale)
        if gruppo is None:
            zona = self._zona(riga.zona)
            self.zona_del_gruppo[riga.ordinale] = zona
            self.gruppi_nuovi.append(
                GruppoNuovo(riga.ordinale, riga.gruppo, Gruppo.tipo_dal_nome(riga.gruppo), zona)
            )
            return
        if self.anni.get(gruppo.pk, 0) > anno:
            return
        zona, prima = self._zona(riga.zona), str(gruppo.zona_id or "")
        if (gruppo.nome, prima) != (riga.gruppo, zona):
            self.zona_del_gruppo[riga.ordinale] = zona
            self.gruppi_cambiati.append(
                GruppoCambiato(
                    gruppo.pk,
                    riga.ordinale,
                    gruppo.nome,
                    riga.gruppo,
                    self.nomi[prima],
                    self.nomi[zona],
                    zona,
                )
            )


def _diverso(capo: Capo, riga: Riga) -> tuple[str, ...]:
    return tuple(
        etichetta
        for campo, etichetta in CAMPI_CAPO.items()
        if getattr(capo, campo) != getattr(riga, campo)
    )


def prepara(lettura: Lettura) -> Piano:
    """Confronta il file con il database, senza scrivere niente."""
    anno, struttura = lettura.anno, _Struttura(lettura)
    codici = {c.codice: c for c in CodiceSocio.objects.select_related("capo")}
    valido_di = {c.capo.codice_valido_id for c in codici.values()}
    # Per ogni persona, l'anno più recente di ciascun codice, prima dell'import
    anni: dict[int, dict[str, int]] = defaultdict(dict)
    for codice in codici.values():
        anni[codice.capo_id][codice.codice] = 0
    for codice_testo, capo_id, ultimo in CodiceSocio.objects.annotate(
        ultimo=Max("censimenti__anno_scout")
    ).values_list("codice", "capo_id", "ultimo"):
        anni[capo_id][codice_testo] = ultimo or 0
    censimenti = {
        c.codice_id: c for c in Censimento.objects.filter(anno_scout=anno).select_related("gruppo")
    }

    avvisi: list[str] = []
    codici_validi: list[tuple[int, str]] = []
    righe = {r.codice: r for r in lettura.righe}
    valido_dopo: dict[int, str] = {}
    for capo_id in sorted({codici[c].capo_id for c in righe if c in codici}):
        dopo = {c: max(a, anno) if c in righe else a for c, a in anni[capo_id].items()}
        massimo = max(dopo.values())
        candidati = sorted(c for c, a in dopo.items() if a == massimo)
        attuale = next((c for c in dopo if codici[c].pk in valido_di), None)
        scelto = attuale if attuale in candidati else candidati[0]
        valido_dopo[capo_id] = scelto
        if scelto != attuale:
            codici_validi.append((capo_id, scelto))
            if len(candidati) > 1:
                avvisi.append(
                    f"{codici[scelto].capo} ha più codici censiti nello stesso anno: vale {scelto}."
                )

    voci = []
    for riga in lettura.righe:
        conosciuto = codici.get(riga.codice)
        zona_corrente = struttura.anno_zona[struttura.zona_del_gruppo[riga.ordinale]] <= anno
        if conosciuto is None:
            voci.append(Voce(riga, None, None, True, zona_corrente, (), "NUOVO"))
            continue
        capo = conosciuto.capo
        recente = max(anni[capo.pk].values()) <= anno
        aggiorna = recente and valido_dopo[capo.pk] == riga.codice
        vecchio = censimenti.get(conosciuto.pk)
        if vecchio is None:
            stato = "NUOVO"
        elif vecchio.gruppo.ordinale == riga.ordinale and all(
            getattr(vecchio, c) == getattr(riga, c) for c in CAMPI_CENSIMENTO
        ):
            stato = "UGUALE"
        else:
            stato = "CAMBIATO"
        voci.append(
            Voce(
                riga,
                capo.pk,
                conosciuto.pk,
                aggiorna,
                recente and zona_corrente and not capo.attivo,
                _diverso(capo, riga) if aggiorna else (),
                stato,
            )
        )

    coperte = {z for z in struttura.zone_presenti if struttura.anno_zona[z] <= anno}
    superate = struttura.zone_presenti - coperte
    disattivati, gruppi_assenti = _assenti(lettura, struttura, coperte)
    if not lettura.presenze_certe:
        if disattivati:
            avvisi.append(
                f"{len(disattivati)} capi non compaiono nel file, ma restano attivi: ci sono righe "
                "senza un codice socio leggibile, che potrebbero essere le loro."
            )
        disattivati = []
    nome = struttura.nomi.__getitem__
    return Piano(
        anno=anno,
        zone_nuove=tuple(sorted(struttura.zone_nuove.items())),
        gruppi_nuovi=tuple(struttura.gruppi_nuovi),
        gruppi_cambiati=tuple(struttura.gruppi_cambiati),
        voci=tuple(voci),
        codici_validi=tuple(codici_validi),
        disattivati=tuple(disattivati),
        zone_coperte=tuple(sorted(map(nome, coperte))),
        zone_superate=tuple(sorted(map(nome, superate))),
        gruppi_assenti=tuple(gruppi_assenti),
        avvisi=tuple(avvisi),
        anomalie=lettura.anomalie,
        ragazzi=lettura.ragazzi,
    )


def _assenti(
    lettura: Lettura, struttura: _Struttura, coperte: set[str]
) -> tuple[list[Persona], list[str]]:
    """Capi attivi delle zone coperte che nel file non ci sono, con nessuno dei loro codici."""
    presenti = set(
        CodiceSocio.objects.filter(codice__in=lettura.codici_presenti).values_list(
            "capo_id", flat=True
        )
    )
    ordinali = {g.pk: o for o, g in struttura.gruppi.items()}
    con_incarico = set(
        Incarico.objects.attivi(timezone.localdate()).values_list("capo_id", flat=True)
    )
    persone, gruppi = [], set()
    attivi = Capo.objects.attivi().con_censimento().select_related("codice_valido")
    for capo in attivi.filter(cens_gruppo__isnull=False):
        ordinale = ordinali[capo.cens_gruppo]
        if struttura.zona_del_gruppo[ordinale] not in coperte or capo.pk in presenti:
            continue
        gruppo = struttura.gruppi[ordinale].nome
        persone.append(
            Persona(capo.pk, str(capo), capo.codice_socio, gruppo, capo.pk in con_incarico)
        )
        if ordinale not in struttura.presenti:
            gruppi.add(gruppo)
    return persone, sorted(gruppi)


# --- Operazioni della segreteria --------------------------------------------------------------


def carica(contenuto: bytes, utente: Any) -> ImportAnagrafica:
    """Salva il file per l'anteprima. FileNonValido o ImportNonPossibile, e non resta niente."""
    lettura = leggi(contenuto, anno_massimo=anno_scout() + 1)
    nuovo = ImportAnagrafica(
        caricato_da=utente,
        impronta=hashlib.sha256(contenuto).hexdigest(),
        anno_scout=lettura.anno,
        righe_ragazzi=lettura.ragazzi,
        file_da_eliminare_subito=lettura.forse_ragazzi,
    )
    occupato = "C'è già un import in attesa: confermalo o annullalo prima di caricarne un altro."
    if ImportAnagrafica.objects.filter(stato=Stato.ANTEPRIMA).exists():
        raise ImportNonPossibile(occupato)
    nuovo.file.save(f"{uuid.uuid4().hex}.csv", ContentFile(contenuto), save=False)
    try:
        with transaction.atomic():
            nuovo.save()
            registra("import.caricato", nuovo, utente=utente, descrizione="File caricato")
    except IntegrityError:
        nuovo.file.delete(save=False)
        raise ImportNonPossibile(occupato) from None
    except Exception:
        nuovo.file.delete(save=False)
        raise
    return nuovo


def piano_di(importazione: ImportAnagrafica) -> Piano:
    try:
        with importazione.file.open("rb") as file:
            contenuto = file.read()
    except FileNotFoundError, ValueError:
        raise ImportNonPossibile("Il file non c'è più: annulla e caricalo di nuovo.") from None
    return prepara(leggi(contenuto, anno_massimo=anno_scout() + 1))


def _in_anteprima(pk: int) -> ImportAnagrafica:
    importazione = ImportAnagrafica.objects.select_for_update().get(pk=pk)
    if importazione.stato != Stato.ANTEPRIMA:
        raise ImportNonPossibile("Questo import è già stato confermato o annullato.")
    return importazione


@transaction.atomic
def conferma(pk: int, impronta: str, utente: Any) -> ImportAnagrafica:
    """Applica tutto o niente. PianoCambiato se il piano non è più quello visto."""
    blocca_anagrafica()
    importazione = _in_anteprima(pk)
    piano = piano_di(importazione)
    if piano.impronta != impronta:
        raise PianoCambiato(
            "Nel frattempo i dati sono cambiati e non è stato importato niente. "
            "Controlla di nuovo l'anteprima, poi conferma."
        )
    presenti = _applica(piano, utente)
    doppioni = cerca_doppioni()
    importazione.stato = Stato.CONFERMATO
    importazione.concluso_il = timezone.now()
    importazione.riepilogo = {**piano.numeri, "doppioni": doppioni}
    importazione.save()
    registra(
        "import.confermato",
        importazione,
        utente=utente,
        descrizione="Import confermato",
        **importazione.riepilogo,
    )
    esito = EsitoImport(
        importazione.pk,
        piano.anno,
        frozenset(presenti),
        frozenset(p.capo for p in piano.disattivati),
    )
    transaction.on_commit(lambda: _dopo(esito))
    _file_dopo_la_fine(importazione)
    return importazione


@transaction.atomic
def annulla(pk: int, utente: Any = None) -> ImportAnagrafica:
    importazione = _in_anteprima(pk)
    importazione.stato = Stato.ANNULLATO
    importazione.concluso_il = timezone.now()
    importazione.save()
    registra("import.annullato", importazione, utente=utente, descrizione="Import annullato")
    _file_dopo_la_fine(importazione)
    return importazione


def _dopo(esito: EsitoImport) -> None:
    for funzione in DOPO_IMPORT:
        try:
            funzione(esito)
        except Exception as errore:  # niente testo dell'errore: può contenere dati personali
            log.error(
                "Dopo l'import %s: %s non riuscita (%s)",
                esito.import_id,
                getattr(funzione, "__name__", funzione),
                type(errore).__name__,
            )


def _elimina_file(importazione: ImportAnagrafica) -> None:
    importazione.file.delete(save=False)
    ImportAnagrafica.objects.filter(pk=importazione.pk).update(file="")


def _file_dopo_la_fine(importazione: ImportAnagrafica) -> None:
    if importazione.file_da_eliminare_subito:
        # Se qui fallisce, ci riprova lo scheduler
        transaction.on_commit(lambda: _elimina_file(importazione), robust=True)


def elimina_file_scaduti() -> int:
    """Quanti file ha tolto. Lavoro periodico (A-08): 30 giorni, o appena possibile se il file contiene ragazzi."""
    quanti = 0
    for importazione in ImportAnagrafica.objects.exclude(file=""):
        in_attesa = importazione.stato == Stato.ANTEPRIMA
        giorni = GIORNI_ANTEPRIMA_RAGAZZI if importazione.file_da_eliminare_subito else GIORNI_FILE
        scaduto = importazione.caricato_il < timezone.now() - datetime.timedelta(days=giorni)
        if in_attesa and scaduto:
            try:
                annulla(importazione.pk)
            except ImportNonPossibile:  # concluso proprio ora
                continue
        if scaduto or (importazione.file_da_eliminare_subito and not in_attesa):
            _elimina_file(importazione)
            quanti += 1
    return quanti


# --- Scrittura --------------------------------------------------------------------------------


def _applica(piano: Piano, utente: Any) -> set[int]:
    adesso = timezone.now()
    zone: dict[str, int | None] = {"": None}
    for chiave, nome in piano.zone_nuove:
        zone[chiave] = Zona.objects.create(nome=nome).pk

    def zona(chiave: str) -> int | None:
        return zone[chiave] if chiave in zone else int(chiave)

    for g in piano.gruppi_nuovi:
        Gruppo.objects.create(ordinale=g.ordinale, nome=g.nome, tipo=g.tipo, zona_id=zona(g.zona))
    for c in piano.gruppi_cambiati:
        gruppo = Gruppo.objects.get(pk=c.gruppo)
        gruppo.nome, gruppo.zona_id = c.nome_dopo, zona(c.zona)
        gruppo.tipo = Gruppo.tipo_dal_nome(c.nome_dopo)
        gruppo.save()
        registra(
            "gruppo.aggiornato",
            gruppo,
            utente=utente,
            descrizione=f"Da «{c.nome_prima}» ({c.zona_prima}) a «{c.nome_dopo}» ({c.zona_dopo})",
        )
    gruppi = dict(Gruppo.objects.values_list("ordinale", "pk"))

    # Persone e codici mai visti
    nuove = piano.nuovi
    persone = Capo.objects.bulk_create(
        [Capo(**_dati(v.riga), attivo=v.attiva) for v in nuove], batch_size=500
    )
    codici = CodiceSocio.objects.bulk_create(
        [CodiceSocio(codice=v.riga.codice, capo=p) for v, p in zip(nuove, persone, strict=True)],
        batch_size=500,
    )
    for persona, creato in zip(persone, codici, strict=True):
        persona.codice_valido = creato
    Capo.objects.bulk_update(persone, ["codice_valido"], batch_size=500)
    id_codici = dict(CodiceSocio.objects.values_list("codice", "pk"))

    # Persone conosciute. Lo storico dice quali dati sono cambiati, mai i valori
    capi = Capo.objects.in_bulk([v.capo for v in piano.voci if v.capo is not None])
    for capo_id, codice_testo in piano.codici_validi:
        capi[capo_id].codice_valido_id = id_codici[codice_testo]
        registra(
            "capo.codice_valido",
            capi[capo_id],
            utente=utente,
            descrizione="Dall'import: ora vale un altro dei suoi codici socio",
            codice=id_codici[codice_testo],
        )
    for v in piano.voci:
        if v.capo is None:
            continue
        capo = capi[v.capo]
        if v.campi_cambiati:
            for campo, valore in _dati(v.riga).items():
                setattr(capo, campo, valore)
            registra(
                "capo.aggiornato",
                capo,
                utente=utente,
                descrizione=f"Dall'import: {', '.join(v.campi_cambiati)}",
            )
        if v.attiva:
            capo.attivo = True
            registra("capo.attivato", capo, utente=utente, descrizione="Di nuovo censito")
    for capo in capi.values():
        capo.aggiornato_il = adesso
    Capo.objects.bulk_update(
        capi.values(), [*CAMPI_CAPO, "attivo", "codice_valido", "aggiornato_il"], batch_size=500
    )

    Censimento.objects.bulk_create(
        [
            Censimento(
                codice_id=id_codici[v.riga.codice],
                anno_scout=piano.anno,
                gruppo_id=gruppi[v.riga.ordinale],
                **{c: getattr(v.riga, c) for c in CAMPI_CENSIMENTO},
            )
            for v in piano.voci
            if v.censimento != "UGUALE"
        ],
        batch_size=500,
        update_conflicts=True,
        unique_fields=["codice", "anno_scout"],
        update_fields=["gruppo", *CAMPI_CENSIMENTO],
    )

    for persona_assente in piano.disattivati:
        capo = Capo.objects.get(pk=persona_assente.capo)
        capo.attivo = False
        capo.save(update_fields=["attivo", "aggiornato_il"])
        registra(
            "capo.disattivato",
            capo,
            utente=utente,
            descrizione=f"Assente dall'import dell'anno scout {piano.anno}",
        )
    return {p.pk for p in persone} | set(capi)


def _dati(riga: Riga) -> dict[str, Any]:
    return {campo: getattr(riga, campo) for campo in CAMPI_CAPO}


assert set(CAMPI_CAPO) <= {f.name for f in fields(Riga)}
