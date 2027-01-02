"""Mette insieme versioni installate e pubblicate, rinvii e prese in carico (D-81)."""

import datetime
from dataclasses import dataclass, field, replace
from typing import Any

from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime

from . import fonti
from .confronto import piu_recente
from .elenco import APPLICATIVI, PIATTAFORME, Piattaforma
from .models import Controllo, Presa, Rinvio
from .server import Installata, Lettura, leggi

BACKUP_ENTRO = datetime.timedelta(days=2)
FINE_VICINA = datetime.timedelta(days=90)
# Per gli altri una serie nuova non chiede niente finché quella in uso è mantenuta
SERIE_NUOVA_SUBITO = {"authentik", "caddy"}

AGGIORNATA, DA_AGGIORNARE, RIMANDATA, IGNOTA = "aggiornata", "aperta", "rimandata", "ignota"
ETICHETTE = {
    AGGIORNATA: ("Aggiornato", "success"),
    DA_AGGIORNARE: ("Da aggiornare", "warning"),
    RIMANDATA: ("Rimandato", "secondary"),
    IGNOTA: ("Non disponibile", "secondary"),
}


@dataclass(frozen=True)
class Voce:
    """`ultima` è la versione a cui passare: rinvii e prese in carico valgono solo per quella."""

    codice: str
    nome: str
    in_uso: str = ""
    ultima: str = ""
    stato: str = IGNOTA
    nota: str = ""
    url: str = ""
    presa: Presa | None = None
    rinvio: Rinvio | None = None

    @property
    def aperta(self) -> bool:
        return self.stato == DA_AGGIORNARE

    @property
    def etichetta(self) -> str:
        return ETICHETTE[self.stato][0]

    @property
    def tono(self) -> str:
        return ETICHETTE[self.stato][1]


@dataclass(frozen=True)
class Riga:
    piattaforma: Piattaforma
    versione: Voce
    linee_guida: Voce
    tema: Voce | None
    applicativi: list[Voce] | None  # None: non si leggono
    installata: Installata
    voci: list[Voce] = field(default_factory=list)

    @property
    def aperte(self) -> list[Voce]:
        return [v for v in self.voci if v.aperta]

    @property
    def riepilogo_applicativi(self) -> tuple[str, str]:
        """(testo, tono). Un dato mancante non diventa mai «aggiornati»."""
        if not self.applicativi:
            return "Non disponibile", "secondary"
        stati = [v.stato for v in self.applicativi]
        if quanti := stati.count(DA_AGGIORNARE):
            return f"{quanti} da aggiornare", "warning"
        if quanti := stati.count(IGNOTA):
            return f"{quanti} non disponibil{'e' if quanti == 1 else 'i'}", "secondary"
        if quanti := stati.count(RIMANDATA):
            return f"{quanti} rimandat{'o' if quanti == 1 else 'i'}", "secondary"
        return "Aggiornati", "success"

    @property
    def dati_mancanti(self) -> bool:
        if not self.piattaforma.sul_server:
            return self.linee_guida.stato == IGNOTA or not self.versione.ultima
        return (
            not self.applicativi
            or self.installata.backup_del is None
            or any(v.stato == IGNOTA for v in self.voci)
        )

    @property
    def riepilogo(self) -> tuple[str, str]:
        if self.backup_vecchio:
            return "Backup da controllare", "danger"
        if self.aperte:
            return f"{len(self.aperte)} da aggiornare", "warning"
        if self.dati_mancanti:
            return "Dati non disponibili", "secondary"
        return "A posto", "success"

    @property
    def backup_vecchio(self) -> bool:
        quando = self.installata.backup_del
        return quando is not None and timezone.now() - quando > BACKUP_ENTRO


@dataclass(frozen=True)
class Quadro:
    righe: list[Riga]
    lettura: Lettura
    controllo: Controllo

    def riga(self, codice: str) -> Riga | None:
        return next((r for r in self.righe if r.piattaforma.codice == codice), None)


def _stato(nuova: object, attuale: object) -> str:
    return {True: DA_AGGIORNARE, False: AGGIORNATA, None: IGNOTA}[piu_recente(nuova, attuale)]


def _data(giorno: datetime.date) -> str:
    return f"{giorno:%d/%m/%Y}"


def _versione(p: Piattaforma, mia: Installata, pubblicata: dict[str, str]) -> Voce:
    url, del_ = pubblicata.get("url", ""), parse_datetime(pubblicata.get("del", ""))
    if p.segue == "pacchetto":
        ultima = pubblicata.get("versione", "")
        nota = "È l'ultima pubblicata: il tema non si installa da solo sul server."
        return Voce("versione", p.nome, ultima=ultima, nota=nota, url=url)
    if p.segue in ("release", "tag"):
        ultima = pubblicata.get("versione", "")
        if mia.versione:
            stato = _stato(ultima, mia.versione)
            return Voce("versione", p.nome, mia.versione, ultima, stato, url=url)
        # Il frontend si aggiorna da `main`: può avere modifiche successive all'ultima release
        nota, stato = "", IGNOTA
        if ultima and mia.commit_del and del_:
            stato = AGGIORNATA if mia.commit_del >= del_ else DA_AGGIORNARE
        if mia.commit_del:
            giorno = _data(timezone.localdate(mia.commit_del))
            nota = f"Il server non è su una release: ha la modifica del {giorno}."
        return Voce("versione", p.nome, mia.commit[:7], ultima, stato, nota, url)
    commit = pubblicata.get("commit", "")
    stato, nota = IGNOTA, ""
    if commit and mia.commit:
        # Il controllo è giornaliero: un server appena aggiornato può essere più avanti
        avanti = bool(mia.commit_del and del_ and mia.commit_del > del_)
        stato = AGGIORNATA if commit == mia.commit or avanti else DA_AGGIORNARE
    if mia.commit_del:
        nota = f"Installata la modifica del {_data(timezone.localdate(mia.commit_del))}."
    return Voce(
        "versione",
        p.nome,
        mia.commit[:7],
        commit[:7],
        stato,
        nota,
        f"https://github.com/{fonti.ORGANIZZAZIONE}/{p.repo}/commits/main" if commit else "",
    )


def _applicativo(codice: str, in_uso: str, elenco: list[dict[str, str]]) -> list[Voce]:
    nome, url = APPLICATIVI[codice], f"https://endoflife.date/{codice}"
    serie = fonti.serie_di(elenco, in_uso)
    if serie is None:
        return [Voce(codice, nome, in_uso, nota="Ultima versione non nota.", url=url)]
    fine = parse_date(serie["fine"]) if serie["fine"] not in ("", "finita") else None
    finita = serie["fine"] == "finita" or (fine is not None and fine <= timezone.localdate())
    vicina = finita or (fine is not None and fine - timezone.localdate() <= FINE_VICINA)
    note = []
    if finita:
        quando = f" dal {_data(fine)}" if fine else ""
        note.append(f"La serie {serie['serie']} non è più mantenuta{quando}.")
    elif fine:
        note.append(f"La serie {serie['serie']} è mantenuta fino al {_data(fine)}.")
    nuova = fonti.serie_piu_recente(elenco, serie["serie"])
    subito = nuova is not None and (vicina or codice in SERIE_NUOVA_SUBITO)
    if nuova and not subito:
        note.append(f"Esiste la serie {nuova['serie']}: per ora non serve.")
    stato = _stato(serie["ultima"], in_uso)
    if finita and nuova is None and stato == AGGIORNATA:
        stato = IGNOTA
    voci = [Voce(codice, nome, in_uso, serie["ultima"], stato, " ".join(note), url)]
    if nuova and subito:
        nota = "È uscita una serie nuova." if not vicina else note[0]
        voci.append(
            Voce(
                f"{codice}-serie",
                f"{nome}, serie {nuova['serie']}",
                in_uso,
                nuova["ultima"],
                DA_AGGIORNARE,
                nota,
                url,
            )
        )
    return voci


def _segna(codice: str, voce: Voce, prese: dict[Any, Presa], rinvii: dict[Any, Rinvio]) -> Voce:
    if not voce.aperta:
        return voce
    rinvio = rinvii.get((codice, voce.codice, voce.ultima))
    return replace(
        voce,
        presa=prese.get((codice, voce.codice, voce.ultima)),
        rinvio=rinvio,
        stato=RIMANDATA if rinvio else voce.stato,
    )


def _per_chiave(righe: Any) -> dict[Any, Any]:
    return {(r.piattaforma, r.voce, r.versione): r for r in righe}


def componi() -> Quadro:
    lettura, controllo = leggi(), Controllo.corrente()
    aperti = {"chiuso_il__isnull": True}
    prese = _per_chiave(Presa.objects.filter(**aperti).select_related("utente__capo"))
    rinvii = _per_chiave(
        Rinvio.objects.filter(riparlarne_il__gt=timezone.localdate(), **aperti).select_related(
            "utente__capo"
        )
    )
    linee = fonti.dati(controllo, "linee-guida") or {}
    tema = fonti.dati(controllo, "tema") or {}
    righe = []
    for p in PIATTAFORME:
        # Con una lettura vecchia non si dice «aggiornato»: il server può essere cambiato
        mia = lettura.piattaforme.get(p.codice, Installata()) if lettura.fresca else Installata()

        def segna(voce: Voce, codice: str = p.codice) -> Voce:
            return _segna(codice, voce, prese, rinvii)

        versione = segna(_versione(p, mia, fonti.dati(controllo, p.codice) or {}))
        corrente, dichiarata = (
            linee.get("versione", ""),
            linee.get("dichiarate", {}).get(p.repo, ""),
        )
        linee_guida = segna(
            Voce(
                "linee-guida",
                "Linee guida",
                dichiarata,
                corrente,
                _stato(corrente, dichiarata),
                url=f"https://github.com/{fonti.ORGANIZZAZIONE}/agesci-campania-linee-guida/blob/main/CHANGELOG.md",
            )
        )
        usa = None
        if mia.tema:
            ultimo = tema.get("versione", "")
            usa = segna(
                Voce(
                    "tema", "Tema AGESCI", mia.tema, ultimo, _stato(ultimo, mia.tema),
                    url=tema.get("url", ""),
                )
            )  # fmt: skip
        applicativi = None
        if mia.applicativi is not None:
            applicativi = [
                segna(voce)
                for codice, in_uso in mia.applicativi.items()
                for voce in _applicativo(codice, in_uso, fonti.dati(controllo, codice) or [])
            ]
        voci = [versione, linee_guida, *([usa] if usa else []), *(applicativi or [])]
        righe.append(Riga(p, versione, linee_guida, usa, applicativi, mia, voci))
    # In cima quelle che chiedono qualcosa; a parità l'ordine dell'elenco
    righe.sort(key=lambda r: not (r.aperte or r.backup_vecchio))
    return Quadro(righe, lettura, controllo)
