"""Tipi di evento iniziali: quelli del modello nazionale di bilancio 3.03 (D-40)."""

from django.db.models import Q

from .models import TipoEvento

M, F = TipoEvento.Variante.METODO, TipoEvento.Variante.FOCA
TIPI = (
    ("evento-nazionale", "Evento nazionale", M),
    ("evento-regionale", "Evento regionale", M),
    ("cfa", "CFA", F),
    ("cfm-lc", "CFM L/C", F),
    ("cfm-eg", "CFM E/G", F),
    ("cfm-rs", "CFM R/S", F),
    ("campo-capi-gruppo", "Campo Capi Gruppo", F),
    ("stage-capi-gruppo-2g", "Stage Capi Gruppo (2 giorni)", F),
    ("stage-capi-gruppo-1g", "Stage Capi Gruppo (1 giorno)", F),
    ("campo-pc-capi", "Campo PC per capi", M),
    ("ross", "ROSS", M),
    ("campo-pc-rs", "Campo PC per R/S", M),
    ("epppi-botteghe", "EPPPI Botteghe", M),
    ("epppi-laboratori", "EPPPI Laboratori", M),
    ("campi-specialita-rs", "Campi di specialità R/S", M),
    ("specialita-squadriglia-eg", "Specialità di squadriglia E/G", M),
    ("piccole-orme", "Piccole Orme", M),
)


def carica_tipi() -> None:
    """Aggiunge i tipi che mancano; quelli già presenti restano come li ha lasciati la segreteria."""
    for n, (codice, nome, variante) in enumerate(TIPI, start=1):
        if not TipoEvento.objects.filter(Q(codice=codice) | Q(nome=nome)).exists():
            TipoEvento.objects.create(codice=codice, nome=nome, variante=variante, ordine=n * 10)
