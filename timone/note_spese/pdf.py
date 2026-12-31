"""PDF della nota con i giustificativi in coda (D-25). Contiene l'IBAN solo mascherato.

Le pagine dei PDF caricati si accodano così come sono: possono avere valore fiscale.
"""

import base64
import io
import logging
from typing import Any

from django.template.loader import render_to_string
from pypdf import PdfReader, PdfWriter
from weasyprint import HTML
from weasyprint.urls import URLFetcher

from .anticipi import conto
from .codice_fiscale import mascherato
from .giustificativi import e_pdf
from .interfacce import piattaforma
from .models import CategoriaSpesa, NotaSpese, RigaSpesa

log = logging.getLogger("timone.note_spese")


def _html_in_pdf(template: str, contesto: dict[str, Any]) -> bytes:
    # Solo dati incorporati: il PDF non deve mai aprire indirizzi o file
    return HTML(
        string=render_to_string(template, contesto),
        url_fetcher=URLFetcher(allowed_protocols=("data",)),
    ).write_pdf()


def _totali_per_voce(righe: list[RigaSpesa]) -> list[tuple[str, int]]:
    """Totali per categoria principale: viaggio, logistica, altre spese."""
    categorie = {c.pk: c for c in CategoriaSpesa.objects.all()}
    totali: dict[int, int] = {}
    for riga in righe:
        nodo = categorie[riga.categoria_id]
        while nodo.padre_id:
            nodo = categorie[nodo.padre_id]
        totali[nodo.pk] = totali.get(nodo.pk, 0) + (riga.importo or 0)
    return [(categorie[pk].nome, t) for pk, t in totali.items()]


def _giustificativi(nota: NotaSpese, righe: list[RigaSpesa]) -> list[bytes]:
    numeri = {r.pk: n for n, r in enumerate(righe, start=1)}
    parti = []
    for n, allegato in enumerate(nota.allegati.prefetch_related("righe"), start=1):
        contesto: dict[str, Any] = {
            "nota": nota,
            "numero": n,
            "righe": sorted(numeri[r.pk] for r in allegato.righe.all()),
        }
        contenuto = b""
        try:
            with allegato.file.open("rb") as file:
                contenuto = file.read()
            if e_pdf(contenuto):
                PdfReader(io.BytesIO(contenuto)).pages[0]
            else:
                contesto["immagine"] = base64.b64encode(contenuto).decode()
        except Exception as errore:  # un file rovinato non deve impedire di avere il PDF
            log.error("Giustificativo %s illeggibile: %s", allegato.pk, type(errore).__name__)
            contesto["illeggibile"] = True
        parti.append(_html_in_pdf("note_spese/pdf_giustificativo.html", contesto))
        if e_pdf(contenuto) and "illeggibile" not in contesto:
            parti.append(contenuto)
    return parti


def genera(nota: NotaSpese, *, completo: bool = True) -> bytes:
    """`completo` = con il codice fiscale in chiaro, per la contabilità e per il titolare."""
    fiscale = piattaforma().codice_fiscale(nota)
    righe = list(
        nota.righe.select_related("categoria", "partenza", "arrivo").prefetch_related("passeggeri")
    )
    corpo = _html_in_pdf(
        "note_spese/pdf_nota.html",
        {
            "nota": nota,
            "righe": righe,
            "conto": conto(nota),
            "totali": _totali_per_voce(righe),
            "firme": nota.autorizzazioni.filter(giro=nota.giro),
            "ente": piattaforma().ente,
            "codice_fiscale": fiscale if completo else mascherato(fiscale),
        },
    )
    unito = PdfWriter()
    for parte in [corpo, *_giustificativi(nota, righe)]:
        unito.append(PdfReader(io.BytesIO(parte)))
    unito.add_metadata({"/Title": str(nota)})
    uscita = io.BytesIO()
    unito.write(uscita)
    return uscita.getvalue()


def nome_file(nota: NotaSpese) -> str:
    """Senza nomi di persona (D-25)."""
    return f"nota-spese-{(nota.numero or f'bozza-{nota.pk}').replace('/', '-')}.pdf"
