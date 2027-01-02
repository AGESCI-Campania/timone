"""Filtri dei template: {% load timone %}."""

import re

from django import template
from django.template import Context
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils.html import format_html
from django.utils.safestring import SafeString, mark_safe

from timone.core.anno import etichetta
from timone.core.denaro import in_euro
from timone.core.guide import indirizzo

register = template.Library()


@register.filter
def euro(centesimi: int | None) -> str:
    return "" if centesimi is None else in_euro(centesimi)


@register.filter
def anno_scout(anno: int | None) -> str:
    return "" if anno is None else etichetta(anno)


@register.filter
def a_capo(email: object) -> SafeString:
    """Un indirizzo lungo va a capo dopo la chiocciola, non in mezzo a una parola."""
    nome, chiocciola, dominio = str(email).partition("@")
    return format_html("{}{}<wbr>{}", nome, chiocciola, dominio)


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


@register.simple_tag
def guida(riferimento: str, testo: str = "Guida") -> SafeString:
    """{% guida "email.md#2-server-smtp" "Guida ai campi" %}: i riferimenti sono in core/guide.py."""
    return format_html(
        '<a href="{}" target="_blank" rel="noopener" class="timone-guida">{} {}</a>',
        indirizzo(riferimento),
        icona("question-circle"),
        testo,
    )


@register.inclusion_tag("componenti/percorso.html", takes_context=True)
def percorso(
    context: Context, titolo: object = "", *genitori: object, da: str = "", apri: str = ""
) -> dict:
    """Breadcrumb: pagina iniziale › modulo › … › questa pagina. Il modulo lo ricava dal menù.

    Le pagine del menù non scrivono niente. Le altre dicono il proprio titolo in `block percorso`:
    {% percorso capo da="anagrafica:capi" %} con la voce di menù da cui si arriva, oppure
    {% percorso "Invio" evento.titolo url %} con le pagine in mezzo, a coppie di nome e indirizzo.
    `apri` è la sezione di «Impostazioni» da riaprire tornando indietro.
    """
    if not context.get("menu_pagina"):
        voci = context.get("percorso") or []  # senza accesso: solo ciò che passa la view
        return {"voci": voci}
    casa = format_html(
        '{}<span class="timone-percorso__casa">Pagina iniziale</span>', icona("sailing")
    )
    voci = [{"label": casa, "url": reverse("home")}]
    if context.get("percorso"):
        return {"voci": voci + context["percorso"]}
    pagina = context["menu_pagina"]
    sezione, sotto = next(
        ((s, v) for s, v in context["menu_sezioni"] if s.url_name == context["menu_aperta"]),
        (None, []),
    )
    if sezione and (titolo or sezione.url_name != pagina):
        url = reverse(sezione.url_name) + (
            # Chi non vede «Impostazioni» arriva da un altro modulo
            f"?apri={apri}#{apri}" if apri and sezione.url_name == "core:impostazioni" else ""
        )
        voci.append({"label": sezione.etichetta, "url": url})
    if titolo:
        voci += [
            {"label": v.etichetta, "url": reverse(v.url_name)} for v in sotto if v.url_name == da
        ]
        voci += [
            {"label": nome, "url": url}
            for nome, url in zip(genitori[::2], genitori[1::2], strict=True)
        ]
        voci.append({"label": titolo})
    else:
        personali = context["menu_personale"]
        voci += [{"label": v.etichetta} for v in [*sotto, *personali] if v.url_name == pagina][:1]
    # Nella pagina iniziale e in quella di un modulo non c'è niente da risalire
    return {"voci": voci if "url" not in voci[-1] else []}
