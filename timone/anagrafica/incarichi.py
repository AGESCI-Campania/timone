"""Incarichi regionali (D-12): assegnazione, date, posti vacanti."""

import datetime
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from django.db import models, transaction
from django.db.models import Q
from django.utils import timezone

from timone.core.storico import registra

from .models import Capo, Incarico, IncaricoQuerySet, TipoIncarico

Posti = TipoIncarico.Posti

# Gli altri moduli (i ruoli, in F2) aggiungono qui le loro funzioni da `ready()`. Girano dopo ogni
# modifica degli incarichi di un capo, nella stessa transazione: un errore annulla tutto.
# Scadenze e inizi futuri non passano da qui: contano le date `dal` e `al` dell'incarico.
DOPO_INCARICO: list[Callable[[Capo], object]] = []


class IncaricoNonValido(Exception):
    """Il messaggio è per l'utente."""


def avvisa_moduli(*capi: Capo) -> None:
    for capo in capi:
        for funzione in DOPO_INCARICO:
            funzione(capo)


def incarichi_attivi(
    capo: Capo | None = None, giorno: datetime.date | None = None
) -> IncaricoQuerySet:
    """Incarichi attivi in un giorno (oggi), di un capo o di tutti. Da qui si derivano i ruoli."""
    attivi = Incarico.objects.attivi(giorno or timezone.localdate()).select_related("tipo", "capo")
    return attivi if capo is None else attivi.filter(capo=capo)


def _nel_periodo(
    incarichi: models.QuerySet[Incarico], dal: datetime.date, al: datetime.date | None
) -> models.QuerySet[Incarico]:
    incarichi = incarichi.filter(Q(al__isnull=True) | Q(al__gte=dal))
    return incarichi if al is None else incarichi.filter(dal__lte=al)


def sovrapposti(capo: Capo) -> bool:
    """Vero se il capo ha due volte lo stesso incarico nello stesso giorno."""
    return any(
        _nel_periodo(capo.incarichi.filter(tipo=i.tipo_id).exclude(pk=i.pk), i.dal, i.al).exists()
        for i in capo.incarichi.all()
    )


def _controlla(incarico: Incarico) -> None:
    dal, al, tipo = incarico.dal, incarico.al, incarico.tipo
    if al is not None and al < dal:
        raise IncaricoNonValido("La fine viene prima dell'inizio.")
    altri = _nel_periodo(
        Incarico.objects.filter(tipo=tipo).exclude(pk=incarico.pk).select_related("capo"), dal, al
    )
    if altri.filter(capo=incarico.capo).exists():
        raise IncaricoNonValido(f"{incarico.capo} ha già questo incarico nello stesso periodo.")
    if tipo.posti == Posti.DIARCHIA:
        altri = altri.filter(capo__sesso=incarico.capo.sesso)
        posto = f"Il posto {incarico.capo.get_sesso_display().lower()}"
    elif tipo.posti == Posti.SINGOLO:
        posto = "L'incarico"
    else:
        return
    occupante = altri.first()
    if occupante:
        fine = f"fino al {occupante.al:%d/%m/%Y}" if occupante.al else "senza data di fine"
        raise IncaricoNonValido(
            f"{posto} è occupato da {occupante.capo} dal {occupante.dal:%d/%m/%Y} {fine}."
        )


def _non_per_se(incarico: Incarico, utente: Any) -> None:
    """Nessuno si dà da solo un incarico che porta un ruolo: resterebbe anche dopo aver perso quello
    su Sestante (D-82)."""
    from timone.accounts.permessi import chi_agisce
    from timone.accounts.ruoli import RUOLI_DA_INCARICO

    account = getattr(incarico.capo, "utente", None)
    if (
        incarico.tipo.codice in RUOLI_DA_INCARICO
        and account is not None
        and account.pk in chi_agisce(utente)
    ):
        raise IncaricoNonValido("Questo incarico per te lo deve gestire un'altra persona.")


def _blocca_tipo(pk: int) -> TipoIncarico:
    """Due assegnazioni contemporanee dello stesso posto passano una alla volta."""
    return TipoIncarico.objects.select_for_update().get(pk=pk)


@transaction.atomic
def assegna(
    tipo: TipoIncarico, capo: Capo, dal: datetime.date, al: datetime.date | None, utente: Any
) -> Incarico:
    tipo = _blocca_tipo(tipo.pk)
    capo = Capo.objects.select_for_update().get(pk=capo.pk)
    if not tipo.attivo:
        raise IncaricoNonValido("Questo tipo di incarico non è più in uso.")
    if not capo.attivo or capo.anonimizzato_il:
        raise IncaricoNonValido("Gli incarichi si assegnano solo ai capi attivi.")
    incarico = Incarico(tipo=tipo, capo=capo, dal=dal, al=al)
    _non_per_se(incarico, utente)
    _controlla(incarico)
    incarico.save()
    registra(
        "incarico.assegnato",
        capo,
        utente=utente,
        descrizione=f"{tipo}, {_periodo(incarico)}",
        incarico=incarico.pk,
    )
    avvisa_moduli(capo)
    return incarico


@transaction.atomic
def cambia_fine(incarico: Incarico, al: datetime.date | None, utente: Any) -> Incarico:
    """Chiude, prolunga o riapre: un incarico non si cancella (D-07)."""
    _blocca_tipo(incarico.tipo_id)
    incarico = Incarico.objects.select_related("tipo", "capo").get(pk=incarico.pk)
    if incarico.al == al:
        return incarico
    prima = _periodo(incarico)
    allunga = incarico.al is not None and (al is None or al > incarico.al)
    if allunga and not incarico.capo.attivo:
        raise IncaricoNonValido("Il capo non è più attivo: l'incarico non si può prolungare.")
    if allunga:
        _non_per_se(incarico, utente)
    incarico.al = al
    _controlla(incarico)
    incarico.save()
    registra(
        "incarico.fine_cambiata",
        incarico.capo,
        utente=utente,
        descrizione=f"{incarico.tipo}: prima {prima}, ora {_periodo(incarico)}",
        incarico=incarico.pk,
    )
    avvisa_moduli(incarico.capo)
    return incarico


@transaction.atomic
def elimina_futuro(incarico: Incarico, utente: Any) -> None:
    """Solo un incarico non ancora iniziato, assegnato per sbaglio."""
    _blocca_tipo(incarico.tipo_id)
    incarico = Incarico.objects.select_related("tipo", "capo").get(pk=incarico.pk)
    if incarico.dal <= timezone.localdate():
        raise IncaricoNonValido("L'incarico è già iniziato: indica la data di fine.")
    capo, descrizione = incarico.capo, f"{incarico.tipo}, {_periodo(incarico)}"
    try:
        incarico.delete()
    except models.ProtectedError:
        raise IncaricoNonValido(
            "L'incarico ha già dato un ruolo: non si può eliminare, indica la data di fine."
        ) from None
    registra("incarico.eliminato", capo, utente=utente, descrizione=descrizione)
    avvisa_moduli(capo)


def _periodo(incarico: Incarico) -> str:
    fine = f"al {incarico.al:%d/%m/%Y}" if incarico.al else "senza data di fine"
    return f"dal {incarico.dal:%d/%m/%Y} {fine}"


# --- Tipi -------------------------------------------------------------------------------------


@transaction.atomic
def salva_tipo(tipo: TipoIncarico, utente: Any) -> TipoIncarico:
    """Crea o modifica un tipo. I posti di chi è già in carica devono restare validi."""
    nuovo = tipo.pk is None
    if not nuovo:
        prima = _blocca_tipo(tipo.pk)
        tipo.codice, tipo.di_sistema = prima.codice, prima.di_sistema
        if prima.di_sistema and (tipo.posti != prima.posti or not tipo.attivo):
            raise IncaricoNonValido("Di questo incarico si possono cambiare solo nome e ordine.")
        oggi = timezone.localdate()
        in_corso = [
            i for i in tipo.incarichi.select_related("capo") if i.al is None or i.al >= oggi
        ]
        if in_corso and not tipo.attivo:
            raise IncaricoNonValido("Ci sono incarichi in corso o futuri: chiudili prima.")
        if tipo.posti != prima.posti:
            for incarico in in_corso:
                incarico.tipo = tipo
                try:
                    _controlla(incarico)
                except IncaricoNonValido as errore:
                    raise IncaricoNonValido(
                        f"Con questi posti gli incarichi in corso non sono validi. {errore}"
                    ) from None
    tipo.save()
    registra(
        "tipo_incarico.creato" if nuovo else "tipo_incarico.modificato",
        tipo,
        utente=utente,
        descrizione=f"{tipo.nome}: {tipo.get_posti_display()}, "
        f"{'in uso' if tipo.attivo else 'non in uso'}",
    )
    return tipo


# --- Quadro degli incarichi -------------------------------------------------------------------


@dataclass(frozen=True)
class Posto:
    etichetta: str
    incarichi: list[Incarico]
    sesso: str = ""

    @property
    def vacante(self) -> bool:
        return not self.incarichi


@dataclass(frozen=True)
class Quadro:
    tipo: TipoIncarico
    posti: list[Posto] = field(default_factory=list)

    @property
    def vacanti(self) -> int:
        return 0 if self.tipo.posti == Posti.LIBERO else sum(p.vacante for p in self.posti)


def quadro(giorno: datetime.date | None = None) -> list[Quadro]:
    """Chi occupa ogni posto in un giorno. Con una persona sola l'altro posto non esiste."""
    per_tipo: dict[int, list[Incarico]] = {}
    for incarico in incarichi_attivi(giorno=giorno).order_by("capo__cognome", "capo__nome"):
        per_tipo.setdefault(incarico.tipo_id, []).append(incarico)
    risultato = []
    for tipo in TipoIncarico.objects.all():
        attivi = per_tipo.get(tipo.pk, [])
        if not tipo.attivo and not attivi:
            continue
        if tipo.posti == Posti.DIARCHIA:
            posti = [
                Posto("Posto femminile", [i for i in attivi if i.capo.sesso == "F"], "F"),
                Posto("Posto maschile", [i for i in attivi if i.capo.sesso == "M"], "M"),
            ]
        else:
            posti = [Posto("" if tipo.posti == Posti.LIBERO else "Incaricato", attivi)]
        risultato.append(Quadro(tipo, posti))
    return risultato


# --- Dati iniziali ----------------------------------------------------------------------------

_D, _S, _L = Posti.DIARCHIA, Posti.SINGOLO, Posti.LIBERO
# (codice, nome, posti, settore, di sistema)
TIPI_INIZIALI = (
    (TipoIncarico.RR, "Responsabili regionali", _D, False, True),
    (TipoIncarico.IRO, "Incaricati all'Organizzazione", _D, False, True),
    ("METODO", "Incaricati al Metodo", _D, False, True),
    ("FOCA", "Incaricati alla Formazione Capi", _D, False, True),
    ("BRANCA_LC", "Incaricati alla Branca L/C", _D, False, True),
    ("BRANCA_EG", "Incaricati alla Branca E/G", _D, False, True),
    ("BRANCA_RS", "Incaricati alla Branca R/S", _D, False, True),
    ("COMUNICAZIONE", "Settore Comunicazione", _S, True, False),
    ("GPN", "Settore Giustizia, Pace e Nonviolenza", _S, True, False),
    ("COMITATO", "Membri del Comitato regionale", _L, False, False),
    ("PATTUGLIA", "Capi pattuglia", _L, False, False),
)


def carica_tipi_iniziali() -> None:
    """In CARICAMENTI: crea i tipi mancanti; quelli che ci sono restano come li ha la segreteria."""
    for posizione, (codice, nome, posti, settore, di_sistema) in enumerate(TIPI_INIZIALI, 1):
        gia = Q(codice=codice) if di_sistema else Q(codice=codice) | Q(nome=nome)
        if not TipoIncarico.objects.filter(gia).exists():
            TipoIncarico.objects.create(
                codice=codice,
                nome=nome,
                posti=posti,
                settore=settore,
                di_sistema=di_sistema,
                ordine=posizione * 10,
            )
