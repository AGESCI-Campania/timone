"""Chi deve stare in una lista, e il confronto con chi c'è su Google (D-60, D-61, D-71, D-72)."""

import datetime
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

from django.conf import settings
from django.db.models import Q
from django.utils import timezone
from django.utils.crypto import salted_hmac

from timone.anagrafica.models import Capo
from timone.core.anno import anno_scout
from timone.pubblici.models import SocioGiovane
from timone.pubblici.services import membri as membri_del_pubblico

from .client import MEMBER, Membro
from .models import Escluso, Iscritto, MailingList, RagazzoInLista

SOGLIA_USCITE = 20  # per cento dei membri gestiti (D-61)
# Se da Google spariscono insieme più di 5 persone e più della soglia può essere un guasto
SPARITI_MINIMI = 5
# Un indirizzo appena aggiunto può non comparire subito nell'elenco di Google
TEMPO_PER_COMPARIRE = datetime.timedelta(hours=1)


def canonico(indirizzo: str) -> str:
    """Google considera uguali le grafie dello stesso Gmail: punti e «+qualcosa» non contano."""
    nome, _, dominio = indirizzo.strip().lower().partition("@")
    if dominio in ("gmail.com", "googlemail.com"):
        return f"{nome.split('+')[0].replace('.', '')}@gmail.com"
    return f"{nome}@{dominio}"


def impronta(indirizzo: str) -> str:
    """Per riconoscere un indirizzo escluso senza conservarlo."""
    return salted_hmac("gruppi_google.escluso", canonico(indirizzo), algorithm="sha256").hexdigest()


def proprietario() -> str:
    return settings.GRUPPI_PROPRIETARIO.strip().lower()


# --- Chi deve esserci ---------------------------------------------------------


@dataclass
class Atteso:
    indirizzo: str
    persone: list[Any]


@dataclass
class Attesi:
    membri: list[Atteso] = field(default_factory=list)
    senza_email: list[Any] = field(default_factory=list)


def _persone(lista: MailingList) -> Iterable[Any]:
    if lista.temporanea:
        return lista.ragazzi.all()
    assert lista.pubblico is not None
    persone = membri_del_pubblico(lista.pubblico)
    if lista.pubblico.minori:
        # Solo i censiti dell'anno in corso (D-71), anche se il pubblico non lo chiede
        persone = persone.filter(anno_scout=anno_scout())
    return persone


def chiave(persona: Any) -> tuple[str, int]:
    """Campo di `Escluso` e numero della persona."""
    campi: dict[type, str] = {Capo: "capo", SocioGiovane: "giovane", RagazzoInLista: "ragazzo"}
    return campi[type(persona)], persona.pk


def esclusi_aperti(lista: MailingList) -> Any:
    return lista.esclusi.filter(riammesso_il__isnull=True).select_related(
        "capo", "giovane", "ragazzo"
    )


def membri_attesi(lista: MailingList) -> Attesi:
    """Un membro per indirizzo, senza gli esclusi e senza la casella proprietaria."""
    fuori: set[Any] = set()
    for escluso in esclusi_aperti(lista):
        fuori.add(escluso.impronta)
        fuori |= {
            ("capo", escluso.capo_id),
            ("giovane", escluso.giovane_id),
            ("ragazzo", escluso.ragazzo_id),
        }
    attesi = Attesi()
    per_casella: dict[str, Atteso] = {}
    for persona in _persone(lista):
        indirizzo = persona.email.strip().lower()
        if chiave(persona) in fuori:
            continue
        if not indirizzo:
            attesi.senza_email.append(persona)
        elif impronta(indirizzo) not in fuori and canonico(indirizzo) != canonico(proprietario()):
            atteso = per_casella.setdefault(canonico(indirizzo), Atteso(indirizzo, []))
            atteso.persone.append(persona)
    attesi.membri = list(per_casella.values())
    return attesi


def in_anagrafica(lista: MailingList, indirizzi: Iterable[str]) -> dict[str, list[Any]]:
    """Casella -> persone conosciute da Timone che la usano, capi o giovani."""
    cercate = {canonico(i) for i in indirizzi}
    trovate: dict[str, list[Any]] = defaultdict(list)
    if not cercate:
        return trovate
    fonti: tuple[Any, ...] = (
        Capo.objects.filter(anonimizzato_il__isnull=True),
        SocioGiovane.objects.all(),
        lista.ragazzi.all(),
    )
    for fonte in fonti:
        for persona in fonte.exclude(email=""):
            if (casella := canonico(persona.email)) in cercate:
                trovate[casella].append(persona)
    return trovate


# --- Confronto con Google -------------------------------------------------------


class Confronto:
    """Attesi, gestiti da Timone (`righe`) e presenti su Google (`membri`).

    Chi è su Google ma non fra i gestiti né fra gli attesi l'ha aggiunto qualcuno a mano: non compare
    da nessuna parte e non si tocca. Lo stesso per gestori e proprietari.
    """

    def __init__(self, attesi: Attesi, righe: Sequence[Iscritto], membri: Sequence[Membro]) -> None:
        per_id = {m.id: m for m in membri if m.id}
        per_casella = {canonico(m.indirizzo): m for m in membri if m.indirizzo}
        limite = timezone.now() - TEMPO_PER_COMPARIRE

        self.presenti: list[tuple[Iscritto, Membro]] = []
        self.usciti_da_soli: list[Iscritto] = []
        self.da_dimenticare: list[Iscritto] = []
        # Casella attesa -> membro, o None se è in arrivo
        gestite: dict[str, Membro | None] = {}
        for riga in righe:
            casella = canonico(riga.indirizzo)
            membro = per_id.get(riga.google_id) or per_casella.get(casella)
            if membro is not None:
                self.presenti.append((riga, membro))
                gestite[casella] = membro
            elif riga.rifiutato or riga.in_uscita:
                self.da_dimenticare.append(riga)
            elif riga.google_id or riga.aggiunto_il < limite:
                self.usciti_da_soli.append(riga)
                gestite[casella] = None
            else:
                gestite[casella] = None

        self.entrano: list[Atteso] = []
        self.trovati: list[tuple[Atteso, Membro]] = []
        for atteso in attesi.membri:
            casella = canonico(atteso.indirizzo)
            membro = gestite.get(casella) or per_casella.get(casella)
            if membro is not None:
                self.trovati.append((atteso, membro))
            elif casella not in gestite:
                self.entrano.append(atteso)

        attese = {canonico(a.indirizzo) for a in attesi.membri}
        self.restano = {m.id for _, m in self.trovati}
        self.escono: list[tuple[Iscritto, Membro]] = []
        for riga, membro in self.presenti:
            if canonico(riga.indirizzo) in attese:
                continue
            if membro.id in self.restano or membro.ruolo != MEMBER:
                self.da_dimenticare.append(riga)  # altra grafia, o promosso a gestore
            else:
                self.escono.append((riga, membro))
        self.gestiti = len({m.id for _, m in self.presenti})
        self.righe = len(righe)

    @property
    def id_in_uscita(self) -> set[str]:
        return {membro.id for _, membro in self.escono}

    @property
    def id_spariti(self) -> set[int]:
        return {riga.pk for riga in self.usciti_da_soli}

    def motivo_per_fermarsi(self, conferma: dict | None) -> str:
        """Vuoto se si può procedere. La conferma vale solo per chi si è visto nell'anteprima."""
        conferma = conferma or {}
        escono, spariti = len(self.id_in_uscita), len(self.usciti_da_soli)
        if escono * 100 > SOGLIA_USCITE * self.gestiti and not (
            self.id_in_uscita <= set(conferma.get("escono", []))
        ):
            return f"L'aggiornamento toglierebbe {escono} membri su {self.gestiti}."
        if (
            spariti > SPARITI_MINIMI
            and spariti * 100 > SOGLIA_USCITE * self.righe
            and not self.id_spariti <= set(conferma.get("spariti", []))
        ):
            return (
                f"Su Google mancano {spariti} membri su {self.righe}: può essere un guasto, "
                "quindi non vengono segnati come usciti da soli."
            )
        return ""


def segna_escluso(
    lista: MailingList,
    indirizzo: str,
    persone: Sequence[Any],
    motivo: str,
    utente: Any = None,
) -> None:
    """Una riga per persona, così resta fuori anche se cambia indirizzo; senza persone una sola."""
    comuni = {
        "lista": lista,
        "impronta": impronta(indirizzo),
        "motivo": motivo,
        "escluso_da": utente,
    }
    righe = [Escluso(**comuni, **dict([_campo(p)])) for p in persone] or [Escluso(**comuni)]
    Escluso.objects.bulk_create(righe)


def _campo(persona: Any) -> tuple[str, Any]:
    return chiave(persona)[0], persona


# --- Conservazione dei dati (A-08) ------------------------------------------------


def dimentica_capo(capo: Capo) -> None:
    """Toglie l'indirizzo di chi viene anonimizzato, se non è anche di un'altra persona.

    Resta l'id di Google: al prossimo aggiornamento Timone può ancora toglierlo dal gruppo.
    """
    persone = [capo, *capo.uniti.all()]
    for casella in {canonico(p.email) for p in persone if p.email}:
        dominio = casella.partition("@")[2]
        righe = Iscritto.objects.select_related("lista").filter(
            Q(indirizzo__iendswith="@gmail.com") | Q(indirizzo__iendswith="@googlemail.com")
            if dominio == "gmail.com"
            else Q(indirizzo__iexact=casella)
        )
        for riga in righe:
            if canonico(riga.indirizzo) != casella:
                continue
            if any(p not in persone for p in in_anagrafica(riga.lista, [casella])[casella]):
                continue
            if riga.google_id:
                riga.indirizzo = f"anonimo-{riga.pk}@timone.invalid"
                riga.save(update_fields=["indirizzo"])
            else:
                riga.delete()
