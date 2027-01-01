"""Filtri dei template: {% load timone %}."""

import re

from django import template
from django.template.loader import render_to_string
from django.utils.safestring import SafeString, mark_safe

from timone.core.anno import etichetta
from timone.core.denaro import in_euro

register = template.Library()


@register.filter
def euro(centesimi: int | None) -> str:
    return "" if centesimi is None else in_euro(centesimi)


@register.filter
def anno_scout(anno: int | None) -> str:
    return "" if anno is None else etichetta(anno)


# --- Componenti comuni delle pagine (stili in static/timone/css/componenti.css) ---------------


@register.simple_tag
def icona(nome: str) -> SafeString:
    """Un disegno di templates/icone, decorativo: accanto va sempre il testo."""
    if not re.fullmatch(r"[a-z0-9-]+", nome):
        raise ValueError(f"Nome di icona non valido: {nome}")
    return mark_safe(render_to_string(f"icone/{nome}.svg").strip())  # noqa: S308 - file del repo


@register.simple_block_tag
def intestazione(content: str, titolo: str, icona: str = "", testo: str = "") -> SafeString:
    """{% intestazione "Note spese" icona="receipt" testo="…" %}pulsanti{% endintestazione %}"""
    contesto = {
        "titolo": titolo,
        "icona": icona,
        "testo": testo,
        "azioni": mark_safe(content.strip()),
    }  # noqa: S308 - già protetto dal template
    return mark_safe(render_to_string("componenti/intestazione.html", contesto))  # noqa: S308


@register.inclusion_tag("componenti/numero.html")
def numero(
    valore: object, etichetta: str, url: str = "", icona: str = "", tono: str = ""
) -> dict[str, object]:
    """Riquadro con un numero, dentro `<div class="timone-griglia">`. `tono`: "", urgente o ok."""
    return {"valore": valore, "etichetta": etichetta, "url": url, "icona": icona, "tono": tono}


@register.simple_block_tag
def vuoto(content: str, testo: str, icona: str = "inbox") -> SafeString:
    """Elenco senza niente: {% vuoto "Nessuna nota." %}<a …>Nuova nota</a>{% endvuoto %}"""
    contesto = {"testo": testo, "icona": icona, "azioni": mark_safe(content.strip())}  # noqa: S308 - già protetto dal template
    return mark_safe(render_to_string("componenti/vuoto.html", contesto))  # noqa: S308
