"""Chi vede le note e chi vede gli IBAN: le sole due regole, per tutto il modulo (§ 8, D-22)."""

from typing import Any

from django.db.models import Q, QuerySet

from .interfacce import piattaforma
from .link import Ospite
from .models import Anticipo, NotaSpese, ProfiloPagamento


def e_beneficiario(utente: Any, oggetto: NotaSpese | Anticipo | ProfiloPagamento) -> bool:
    if isinstance(utente, Ospite):
        return isinstance(oggetto, NotaSpese) and oggetto.pk == utente.nota_id
    capo = piattaforma().capo_id(utente)
    return capo is not None and capo == oggetto.capo_id


def vede_oltre_alle_proprie(utente: Any) -> bool:
    p = piattaforma()
    return (
        p.e_segreteria(utente)
        or p.e_organizzazione(utente)
        or p.titolare_per(utente, p.collegio()) is not None
        or bool(p.centri_incaricato(utente))
    )


def lavora(utente: Any) -> bool:
    """Ha note da verificare, autorizzare o pagare."""
    p = piattaforma()
    return p.e_segreteria(utente) or p.titolare_per(utente, p.collegio()) is not None


def accede(utente: Any) -> bool:
    return piattaforma().capo_id(utente) is not None or vede_oltre_alle_proprie(utente)


def _regola(utente: Any, inviate: Q) -> Q | None:
    """La regola di § 8, uguale per note e anticipi. None = tutto."""
    p = piattaforma()
    if p.e_segreteria(utente):
        return None
    capo = p.capo_id(utente)
    proprie = Q(capo=capo) if capo is not None else Q(pk__in=())
    if p.e_organizzazione(utente) or p.titolare_per(utente, p.collegio()):
        return proprie | inviate
    return proprie | inviate & Q(centro__in=p.centri_incaricato(utente))


def visibili(utente: Any) -> QuerySet[NotaSpese]:
    """Segreteria e amministratore: tutte. Le bozze degli altri non le vede nessun altro.

    Chi autorizza (Incaricati all'Organizzazione; Responsabili regionali solo se quelli mancano)
    vede tutte le note inviate; un incaricato quelle dei propri centri; un capo le proprie; chi è
    entrato con un link solo quella.
    """
    if isinstance(utente, Ospite):
        return NotaSpese.objects.filter(pk=utente.nota_id)
    regola = _regola(utente, Q(numero__isnull=False))
    return NotaSpese.objects.all() if regola is None else NotaSpese.objects.filter(regola)


def anticipi_visibili(utente: Any) -> QuerySet[Anticipo]:
    """Stessa regola delle note. Un anticipo non ha bozza: è inviato appena si chiede."""
    regola = _regola(utente, Q(pk__isnull=False))
    return Anticipo.objects.all() if regola is None else Anticipo.objects.filter(regola)


def vede_iban(utente: Any, oggetto: NotaSpese | Anticipo | ProfiloPagamento) -> bool:
    """In chiaro solo al titolare e alla segreteria. Mai con un link: potrebbe averlo un altro."""
    if isinstance(utente, Ospite):
        return False
    return e_beneficiario(utente, oggetto) or piattaforma().e_segreteria(utente)


def iban_in_chiaro(utente: Any, oggetto: NotaSpese | Anticipo | ProfiloPagamento) -> str:
    """L'IBAN per chi lo può vedere, mascherato per tutti gli altri."""
    return oggetto._iban() if vede_iban(utente, oggetto) else oggetto.iban_mascherato
