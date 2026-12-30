"""Anonimizzazione di un capo (A-08). La scadenza sta in `scaduti`.

Restano la riga, gli incarichi e tutto ciò che punta alla persona; spariscono i dati personali.
"""

import datetime
from collections.abc import Callable
from typing import Any

from django.db import transaction
from django.db.models import Exists, OuterRef, ProtectedError, Q, QuerySet
from django.utils import timezone

from timone.core.anno import anno_scout
from timone.core.storico import di, dimentica, registra

from .blocco import blocca_anagrafica
from .incarichi import incarichi_attivi
from .models import BeneficiarioEsterno, Capo, Censimento, PossibileDoppione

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


ANNI_DALL_ULTIMO_CENSIMENTO = 2


def scaduti() -> QuerySet[Capo]:
    """Non più attivi, con l'ultimo anno di censimento finito da almeno 24 mesi."""
    recenti = Censimento.objects.filter(
        codice__capo=OuterRef("pk"), anno_scout__gte=anno_scout() - ANNI_DALL_ULTIMO_CENSIMENTO
    )
    return Capo.objects.filter(
        ~Exists(recenti), attivo=False, anonimizzato_il__isnull=True, unito_a__isnull=True
    )


def anonimizza_scaduti() -> int:
    return sum(anonimizza(capo) for capo in scaduti())


ESTERNI_SENZA_DOCUMENTI = datetime.timedelta(days=731)  # 24 mesi, per eccesso


def elimina_esterni_scaduti() -> int:
    """Persone non socie senza più note né anticipi, che nessuno ha toccato da 24 mesi."""
    limite, quanti = timezone.now() - ESTERNI_SENZA_DOCUMENTI, 0
    for esterno in BeneficiarioEsterno.objects.all():
        ultima = di(esterno).first()  # la prima è la più recente
        if ultima is None or ultima.quando >= limite:
            continue
        try:
            with transaction.atomic():
                dimentica(esterno)
                esterno.delete()
        except ProtectedError:  # ha ancora documenti
            continue
        quanti += 1
    return quanti
