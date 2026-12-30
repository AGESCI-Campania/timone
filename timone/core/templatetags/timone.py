"""Filtri dei template: {% load timone %}."""

from django import template

from timone.core.anno import etichetta
from timone.core.denaro import in_euro

register = template.Library()


@register.filter
def euro(centesimi: int | None) -> str:
    return "" if centesimi is None else in_euro(centesimi)


@register.filter
def anno_scout(anno: int | None) -> str:
    return "" if anno is None else etichetta(anno)
