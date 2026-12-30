"""File per la segreteria (D-25): note, spese e anticipi in csv o xlsx, e i totali dell'anno.

Mai IBAN, intestatario, targhe o passeggeri. Gli importi stanno in due colonne: centesimi interi,
per i conti, ed euro, da leggere. I testi scritti dalle persone non diventano mai formule.
"""

import csv
import io
import re
from collections.abc import Iterator
from decimal import Decimal
from typing import Any

from django.db.models import Count, F, QuerySet, Sum
from openpyxl import Workbook
from openpyxl.styles import Font

from timone.core.anno import etichetta

from .anticipi import conto
from .filtri import Filtri
from .models import Anticipo, NotaSpese, RigaSpesa, Stato, StatoAnticipo
from .visibilita import anticipi_visibili, visibili

FORMATI = {
    "csv": "text/csv; charset=utf-8",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}
_FORMULA = ("=", "+", "-", "@", "\t", "\r", "\n")
_DI_CONTROLLO = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")  # Excel non li accetta

type Tabella = tuple[list[str], Iterator[list[Any]]]


def _testo(valore: Any) -> Any:
    """Un apostrofo davanti a ciò che un foglio di calcolo eseguirebbe."""
    if not isinstance(valore, str):
        return valore
    valore = _DI_CONTROLLO.sub(" ", valore)
    return f"'{valore}" if valore.startswith(_FORMULA) else valore


def _euro(centesimi: int | None) -> list[Any]:
    if centesimi is None:
        return [None, None]
    return [centesimi, Decimal(centesimi).scaleb(-2)]


def _colonne_importo(*nomi: str) -> list[str]:
    return [c for nome in nomi for c in (f"{nome} (centesimi)", f"{nome} (euro)")]


def _comuni(documento: NotaSpese | Anticipo) -> list[Any]:
    centro = documento.centro
    return [
        documento.beneficiario,
        "socio" if documento.capo_id else "non socio",
        documento.gruppo,
        documento.evento.titolo,
        centro.codice if centro else "",
        centro.nome if centro else "",
        documento.get_stato_display(),  # type: ignore[union-attr]
    ]


_INTESTAZIONI_COMUNI = [
    "Beneficiario",
    "Tipo",
    "Gruppo",
    "Evento",
    "Codice centro",
    "Centro di costo",
    "Stato",
]


def _giorno(quando: Any) -> Any:
    return quando.date() if quando else None


def note(documenti: QuerySet[NotaSpese]) -> Tabella:
    def righe() -> Iterator[list[Any]]:
        for n in documenti.prefetch_related("righe"):
            c = conto(n)
            yield [
                n.numero or "bozza",
                etichetta(n.anno_spesa) if n.anno_spesa else "",
                *_comuni(n),
                _giorno(n.inviata_il),
                *_euro(c.spese),
                *_euro(c.anticipo),
                *_euro(c.da_pagare),
                *_euro(c.da_restituire),
                n.pagata_il,
                n.riferimento_pagamento,
            ]

    return [
        "Nota",
        "Anno scout",
        *_INTESTAZIONI_COMUNI,
        "Inviata il",
        *_colonne_importo("Spese", "Anticipo", "Da pagare", "Da restituire"),
        "Pagata il",
        "Riferimento",
    ], righe()


def righe(documenti: QuerySet[NotaSpese]) -> Tabella:
    spese = (
        RigaSpesa.objects.filter(nota__in=documenti.order_by().values("pk"))
        .select_related("categoria", "nota__capo", "nota__esterno", "nota__evento", "nota__centro")
        .prefetch_related("allegati")
        .order_by("nota__numero", "nota", "data", "pk")
    )

    def valori() -> Iterator[list[Any]]:
        for r in spese:
            yield [
                r.nota.numero or "bozza",
                *_comuni(r.nota),
                r.data,
                r.categoria.nome,
                r.descrizione,
                r.tratta,
                r.km,
                *_euro(r.importo_richiesto),
                *_euro(r.importo),
                len(r.allegati.all()),
            ]

    return [
        "Nota",
        *_INTESTAZIONI_COMUNI,
        "Data",
        "Categoria",
        "Descrizione",
        "Tratta",
        "Km",
        *_colonne_importo("Chiesto", "Riconosciuto"),
        "Giustificativi",
    ], valori()


def anticipi(documenti: QuerySet[Anticipo]) -> Tabella:
    def righe() -> Iterator[list[Any]]:
        for a in documenti.select_related("nota"):
            yield [
                a.pk,
                *_comuni(a),
                a.scopo,
                _giorno(a.creato_il),
                *_euro(a.importo_richiesto),
                *_euro(a.importo),
                a.erogato_il,
                a.riferimento,
                a.nota.numero if a.nota else "",
                *_euro(a.scalato),
                *_euro(a.restituito),
                a.restituito_il,
                a.riferimento_restituzione,
            ]

    return [
        "Anticipo",
        *_INTESTAZIONI_COMUNI,
        "A che cosa serve",
        "Chiesto il",
        *_colonne_importo("Chiesto", "Riconosciuto"),
        "Versato il",
        "Riferimento",
        "Nota",
        *_colonne_importo("Scalato", "Restituito"),
        "Restituito il",
        "Riferimento della restituzione",
    ], righe()


COSE = ("note", "righe", "anticipi")


def tabella(cosa: str, utente: Any, filtri: Filtri) -> Tabella:
    con_dati = ("capo", "esterno", "evento", "centro")
    if cosa == "anticipi":
        return anticipi(filtri.anticipi(anticipi_visibili(utente).select_related(*con_dati)))
    scelte = filtri.note(visibili(utente).select_related(*con_dati))
    return note(scelte) if cosa == "note" else righe(scelte)


def _csv(intestazioni: list[str], valori: Iterator[list[Any]]) -> tuple[bytes, int]:
    """Punto e virgola e BOM: è ciò che Excel in italiano apre senza chiedere nulla."""

    def cella(v: Any) -> Any:
        if isinstance(v, Decimal):
            return str(v).replace(".", ",")
        return f"{v:%d/%m/%Y}" if hasattr(v, "strftime") else _testo(v)

    uscita, n = io.StringIO(), 0
    scrittore = csv.writer(uscita, delimiter=";")
    scrittore.writerow(intestazioni)
    for riga in valori:
        scrittore.writerow([cella(v) for v in riga])
        n += 1
    return uscita.getvalue().encode("utf-8-sig"), n


def _xlsx(intestazioni: list[str], valori: Iterator[list[Any]]) -> tuple[bytes, int]:
    libro, n = Workbook(), 0
    foglio = libro.active
    assert foglio is not None
    foglio.append(intestazioni)
    for cella in foglio[1]:
        cella.font = Font(bold=True)
    foglio.freeze_panes = "A2"
    for riga in valori:
        foglio.append([_testo(v) for v in riga])
        n += 1
    for colonna, nome in enumerate(intestazioni, start=1):
        formato = "#,##0.00" if nome.endswith("(euro)") else ""
        for (cella,) in foglio.iter_rows(min_row=2, min_col=colonna, max_col=colonna):
            if formato:
                cella.number_format = formato
            elif hasattr(cella.value, "strftime"):
                cella.number_format = "dd/mm/yyyy"
    uscita = io.BytesIO()
    libro.save(uscita)
    return uscita.getvalue(), n


def crea(cosa: str, formato: str, utente: Any, filtri: Filtri) -> tuple[bytes, int]:
    """Il file e quante righe contiene."""
    return (_csv if formato == "csv" else _xlsx)(*tabella(cosa, utente, filtri))


# --- Totali dell'anno ---------------------------------------------------------------------


def report(anno: int) -> dict[str, Any]:
    """Stati: note di quell'anno di spesa. Categorie e centri: note pagate in quell'anno, come nel
    budget. Anticipi: versati in quell'anno."""
    nomi = dict(Stato.choices)
    stati = (
        NotaSpese.objects.filter(anno_spesa=anno)
        .order_by()
        .values("stato")
        .annotate(numero=Count("pk", distinct=True), spese=Sum("righe__importo"))
    )
    per_stato = {r["stato"]: r for r in stati}
    pagate = RigaSpesa.objects.filter(nota__stato=Stato.LIQUIDATA, nota__anno_pagamento=anno)
    versati = Anticipo.objects.filter(anno_erogazione=anno)
    somma = versati.aggregate(
        numero=Count("pk"), versato=Sum("importo"), scalato=Sum("scalato", default=0)
    )
    restituito = versati.filter(restituito_il__isnull=False).aggregate(
        s=Sum(F("importo") - F("scalato"), default=0)
    )["s"]
    aperto = versati.filter(stato=StatoAnticipo.EROGATO).aggregate(
        s=Sum(F("importo") - F("scalato"), default=0)
    )["s"]
    return {
        "stati": [
            (nomi[s], per_stato[s]["numero"], per_stato[s]["spese"] or 0)
            for s in Stato.values
            if s in per_stato
        ],
        "categorie": pagate.order_by("categoria__nome")
        .values_list("categoria__nome")
        .annotate(totale=Sum("importo", default=0)),
        "centri": pagate.order_by("nota__centro__codice")
        .values_list("nota__centro__nome")
        .annotate(totale=Sum("importo", default=0)),
        "pagato": pagate.aggregate(s=Sum("importo", default=0))["s"],
        "anticipi": {**somma, "restituito": restituito, "aperto": aperto},
    }
