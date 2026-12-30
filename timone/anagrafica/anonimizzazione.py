"""Anonimizzazione di un capo (A-08). La scadenza la decide chi chiama (F10).

Restano la riga, gli incarichi e tutto ciò che punta alla persona; spariscono i dati personali.
"""

from collections.abc import Callable
from typing import Any

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from timone.core.storico import registra

from .blocco import blocca_anagrafica
from .incarichi import incarichi_attivi
from .models import Capo, Censimento, PossibileDoppione

# Un modulo che conserva documenti contabili di un capo aggiunge qui, da `ready()`, una funzione che
# risponde vero finché servono: la persona resta identificabile.
TRATTIENI: list[Callable[[Capo], bool]] = []

# Un modulo con altri dati personali del capo (account, IBAN) aggiunge qui la funzione che li toglie.
# Gira nella stessa transazione.
ANONIMIZZA_ANCHE: list[Callable[[Capo], object]] = []


def trattenuto(capo: Capo) -> bool:
    return any(trattieni(capo) for trattieni in TRATTIENI)


@transaction.atomic
def anonimizza(capo: Capo, utente: Any = None) -> bool:
    """Vero se i dati sono stati tolti; falso se il capo è attivo, trattenuto o già anonimo."""
    blocca_anagrafica()
    capo = Capo.objects.select_for_update().get(pk=capo.pk)
    if capo.attivo or capo.anonimizzato_il or capo.unito_a_id:
        return False
    if incarichi_attivi(capo).exists() or trattenuto(capo):
        return False
    for funzione in ANONIMIZZA_ANCHE:
        funzione(capo)
    codici = list(capo.codici.all())
    PossibileDoppione.objects.filter(Q(codice_a__in=codici) | Q(codice_b__in=codici)).delete()
    Censimento.objects.filter(codice__in=codici).delete()
    for codice in codici:
        codice.codice = f"X{codice.pk}"  # se la persona torna, l'import la crea da capo
        codice.save()
    for riga in (capo, *capo.uniti.all()):
        riga.nome, riga.cognome = "anonimo", "Capo"
        riga.data_nascita = None
        riga.codice_fiscale = riga.email = riga.cellulare = ""
        riga.anonimizzato_il = timezone.now()
        riga.save()
    registra("capo.anonimizzato", capo, utente=utente, descrizione="Dati personali eliminati")
    return True
