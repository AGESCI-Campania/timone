"""Importi in centesimi interi (D-11): mai float."""

import re
from decimal import ROUND_HALF_UP, Decimal

_IMPORTO = re.compile(r"-?(\d{1,3}(\.\d{3})+|\d+)(,\d{1,2})?")


def in_euro(centesimi: int) -> str:
    """123456 -> «1.234,56 €»."""
    segno = "-" if centesimi < 0 else ""
    euro, cent = divmod(abs(centesimi), 100)
    return f"{segno}{euro:,}".replace(",", ".") + f",{cent:02d} €"


def da_testo(testo: str) -> int:
    """«1.234,5» -> 123450. Il punto separa solo le migliaia. ValueError se non è un importo."""
    pulito = testo.replace("€", "").strip()
    if not _IMPORTO.fullmatch(pulito):
        raise ValueError("Importo non valido: usa la virgola per i centesimi, per esempio 12,50.")
    return int(Decimal(pulito.replace(".", "").replace(",", ".")) * 100)


def arrotonda(centesimi: Decimal) -> int:
    """Al centesimo, metà per eccesso (lontano dallo zero)."""
    return int(centesimi.quantize(Decimal(1), rounding=ROUND_HALF_UP))
