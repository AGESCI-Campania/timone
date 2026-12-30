"""Import dei centri e dei budget da xlsx (D-24): modello, anteprima, conferma.

La lettura è in funzioni pure; il confronto con il database si rifà alla conferma.
"""

import io
import zipfile
from dataclasses import dataclass, field
from decimal import Decimal
from typing import IO, Any

from django.db import transaction
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font

from timone.core.denaro import da_testo

from .models import Budget, CentroDiCosto
from .services import imposta_budget, in_albero, salva_centro

INTESTAZIONI = (
    "Codice",
    "Nome",
    "Codice del centro padre",
    "Budget",
    "Già speso prima di Timone",
)
MAX_RIGHE = 1000
BYTE_MASSIMI = 5 * 1024 * 1024
BYTE_APERTI_MASSIMI = 50 * 1024 * 1024


class FileNonValido(Exception):
    """Messaggio per l'utente."""


@dataclass
class Riga:
    numero: int  # riga del foglio
    codice: str
    nome: str
    padre: str
    budget: int | None  # None = cella vuota
    speso_prima: int | None
    anomalie: list[str] = field(default_factory=list)
    esito: str = ""


def _testo(valore: Any) -> str:
    if isinstance(valore, float) and valore.is_integer():
        valore = int(valore)
    return "" if valore is None else " ".join(str(valore).split())


def _centesimi(valore: Any) -> int | None:
    """Le celle numeriche arrivano come int o float: si passa dal testo, mai da calcoli in float."""
    if valore is None or valore == "":
        return None
    if isinstance(valore, bool):
        raise ValueError
    if isinstance(valore, int | float):
        importo = Decimal(str(valore)) * 100
        if not importo.is_finite() or importo != importo.to_integral_value():
            raise ValueError
        centesimi = int(importo)
    else:
        centesimi = da_testo(str(valore))
    if centesimi < 0 or centesimi > 10**12:
        raise ValueError
    return centesimi


def leggi(file: IO[bytes]) -> list[Riga]:
    contenuto = file.read(BYTE_MASSIMI + 1)
    if len(contenuto) > BYTE_MASSIMI:
        raise FileNonValido("Il file è troppo grande.")
    try:
        with zipfile.ZipFile(io.BytesIO(contenuto)) as archivio:
            if sum(voce.file_size for voce in archivio.infolist()) > BYTE_APERTI_MASSIMI:
                raise FileNonValido("Il file è troppo grande.")
        cartella = load_workbook(io.BytesIO(contenuto), read_only=True, data_only=True)
        foglio = cartella.worksheets[0]
        valori = [r[:5] for r in foglio.iter_rows(max_row=MAX_RIGHE + 2, values_only=True)]
    except FileNonValido:
        raise
    except Exception:  # openpyxl solleva eccezioni di ogni genere sui file rovinati
        raise FileNonValido("Il file non è un foglio Excel (.xlsx) leggibile.") from None
    if not valori or tuple(_testo(v) for v in valori[0]) != INTESTAZIONI:
        raise FileNonValido("Le colonne non sono quelle del modello: scaricalo e usa quello.")
    if len(valori) > MAX_RIGHE + 1:
        raise FileNonValido(f"Il file ha più di {MAX_RIGHE} righe.")
    righe = []
    for numero, celle in enumerate(valori[1:], start=2):
        if all(_testo(c) == "" for c in celle):
            continue
        riga = Riga(numero, _testo(celle[0]), _testo(celle[1]), _testo(celle[2]), None, None)
        for campo, cella, nome in (("budget", 3, "budget"), ("speso_prima", 4, "già speso")):
            try:
                setattr(riga, campo, _centesimi(celle[cella]))
            except ValueError:
                riga.anomalie.append(f"L'importo «{nome}» non è valido.")
        righe.append(riga)
    if not righe:
        raise FileNonValido("Il file non contiene centri.")
    return righe


def analizza(righe: list[Riga], anno: int) -> list[Riga]:
    """Aggiunge anomalie ed esito, confrontando con i centri che ci sono."""
    centri = {c.codice: c for c in CentroDiCosto.objects.select_related("padre")}
    budget = {b.centro.codice: b for b in Budget.objects.filter(anno=anno).select_related("centro")}
    padri = {c.codice: c.padre.codice if c.padre else "" for c in centri.values()}
    visti: set[str] = set()
    for riga in righe:
        if not riga.codice or len(riga.codice) > 20:
            riga.anomalie.append("Il codice manca o supera i 20 caratteri.")
        if not riga.nome or len(riga.nome) > 120:
            riga.anomalie.append("Il nome manca o supera i 120 caratteri.")
        if riga.codice in visti:
            riga.anomalie.append("Il codice compare più volte nel file.")
        visti.add(riga.codice)
        padri[riga.codice] = riga.padre
    for riga in righe:
        if riga.padre and riga.padre not in padri:
            riga.anomalie.append(f"Il centro padre «{riga.padre}» non esiste.")
        nodo, passati = riga.padre, {riga.codice}
        while nodo:
            if nodo in passati:
                riga.anomalie.append("Il centro finirebbe sotto sé stesso.")
                break
            passati.add(nodo)
            nodo = padri.get(nodo, "")
        centro = centri.get(riga.codice)
        if centro is None:
            riga.esito = "Nuovo"
            continue
        attuale = budget.get(riga.codice)
        cambia = (
            centro.nome != riga.nome
            or (centro.padre.codice if centro.padre else "") != riga.padre
            or (riga.budget is not None and riga.budget != (attuale.importo if attuale else None))
            or (
                riga.speso_prima is not None
                and riga.speso_prima != (attuale.speso_prima if attuale else 0)
            )
        )
        riga.esito = "Aggiornato" if cambia else "Invariato"
    return righe


@transaction.atomic
def conferma(righe: list[Riga], anno: int, utente: Any) -> int:
    """Tutto o niente; ripetibile senza effetti. Le celle vuote non cambiano l'importo che c'è."""
    for riga in righe:
        riga.anomalie = []
    analizza(righe, anno)
    if any(r.anomalie for r in righe):
        raise FileNonValido("Nel frattempo i centri sono cambiati: ricarica il file.")
    da_fare = [r for r in righe if r.esito != "Invariato"]
    centri = {c.codice: c for c in CentroDiCosto.objects.select_for_update()}
    for riga in da_fare:  # prima i centri, poi i padri: nel file l'ordine è libero
        if riga.codice not in centri:
            centri[riga.codice] = salva_centro(
                CentroDiCosto(codice=riga.codice, nome=riga.nome), utente
            )
    # Tutti i padri dagli stessi oggetti: il controllo dei cicli vede la situazione finale
    per_pk = {c.pk: c for c in centri.values()}
    for centro in centri.values():
        centro.padre = per_pk[centro.padre_id] if centro.padre_id else None
    for riga in da_fare:
        centro = centri[riga.codice]
        centro.nome, centro.padre = riga.nome, centri[riga.padre] if riga.padre else None
    for riga in da_fare:
        salva_centro(centri[riga.codice], utente)
        attuale = Budget.objects.filter(centro=centri[riga.codice], anno=anno).first()
        if riga.budget is not None or riga.speso_prima is not None:
            imposta_budget(
                centri[riga.codice],
                anno,
                importo=(
                    riga.budget
                    if riga.budget is not None
                    else (attuale.importo if attuale else None)
                ),
                speso_prima=(
                    riga.speso_prima
                    if riga.speso_prima is not None
                    else (attuale.speso_prima if attuale else 0)
                ),
                utente=utente,
            )
    return len(da_fare)


def modello(anno: int) -> bytes:
    """Il modello, già compilato con i centri che ci sono."""
    cartella = Workbook()
    foglio = cartella.worksheets[0]
    foglio.title = "Centri di costo"
    foglio.append(INTESTAZIONI)
    for cella in foglio[1]:
        cella.font = Font(bold=True)
    budget = {b.centro_id: b for b in Budget.objects.filter(anno=anno)}
    for centro, _ in in_albero(CentroDiCosto.objects.select_related("padre")):
        voce = budget.get(centro.pk)
        importi = [
            None if v is None else Decimal(v) / 100
            for v in ((voce.importo, voce.speso_prima) if voce else (None, None))
        ]
        foglio.append(
            [centro.codice, centro.nome, centro.padre.codice if centro.padre else "", *importi]
        )
        for cella in foglio[foglio.max_row][:3]:
            cella.data_type = "s"  # un nome che inizia con = non diventa una formula
    for colonna, larghezza in zip("ABCDE", (14, 40, 26, 16, 28), strict=True):
        foglio.column_dimensions[colonna].width = larghezza
    uscita = io.BytesIO()
    cartella.save(uscita)
    return uscita.getvalue()
