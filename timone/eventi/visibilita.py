"""L'unica funzione di visibilità di eventi e bilanci (§ 8, D-45).

Il bilancio si vede se si vede l'evento. Chi vede non modifica: chi può fare che cosa lo dicono i
servizi, che partono dai soggetti dell'evento calcolati qui.
"""

from typing import Any

from django.db.models import Exists, OuterRef, Q, QuerySet

from timone.accounts import permessi
from timone.anagrafica.models import Capo

from .models import CapoCampo, DelegaEvento, Evento


def visibili(utente: Any) -> QuerySet[Evento]:
    eventi = Evento.objects.correnti()
    if permessi.e_segreteria(utente):
        return eventi
    # Quelli creati da un capo e non ancora convalidati li vede solo la segreteria
    eventi = eventi.filter(convalidato=True)
    if permessi.e_iro(utente) or permessi.e_rr(utente):
        return eventi
    regola: Any = Q(pk__in=())
    centri = permessi.centri_incaricato(utente)
    if centri:
        regola |= Q(centro__in=centri)
    if permessi.e_capo(utente):
        regola |= Exists(
            CapoCampo.objects.attivi().filter(evento=OuterRef("pk"), capo=utente.capo_id)
        )
        regola |= Exists(
            DelegaEvento.objects.attive().filter(
                capocampo__evento=OuterRef("pk"), delegato=utente.capo_id
            )
        )
    return eventi.filter(regola)


def vede_il_modulo(utente: Any) -> bool:
    """Voce di menù: a chi ha un ruolo che legge tutto o almeno un evento."""
    return (
        permessi.e_segreteria(utente)
        or permessi.e_iro(utente)
        or permessi.e_rr(utente)
        or visibili(utente).exists()
    )


def capocampo_di(utente: Any, evento: Evento) -> CapoCampo | None:
    if not permessi.e_capo(utente):
        return None
    return evento.capicampo.attivi().filter(capo=utente.capo_id).first()  # type: ignore[attr-defined]


def soggetti(evento: Evento) -> list[Capo]:
    """Chi può essere compilatore: i capicampo e i loro delegati, dal primo accesso (D-42)."""
    capicampo = [c.capo for c in evento.capicampo.attivi().select_related("capo")]  # type: ignore[attr-defined]
    delegati = [
        d.delegato
        for d in DelegaEvento.objects.attive()
        .filter(capocampo__evento=evento, delegato__utente__last_login__isnull=False)
        .select_related("delegato")
    ]
    return list({c.pk: c for c in (*capicampo, *delegati)}.values())


def e_soggetto(utente: Any, evento: Evento) -> bool:
    return permessi.e_capo(utente) and utente.capo_id in {c.pk for c in soggetti(evento)}
