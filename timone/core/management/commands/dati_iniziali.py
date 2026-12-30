"""manage.py dati_iniziali — carica i dati iniziali dei moduli (A-04).

Lo eseguono installa.sh e aggiorna.sh: ogni funzione dell'elenco deve essere ripetibile e non
deve sovrascrivere le modifiche fatte dalla segreteria.
"""

from collections.abc import Callable

from django.core.management.base import BaseCommand
from django.db import transaction

# Ogni modulo aggiunge qui la propria funzione (tariffe, categorie, tipi di evento, causali)
CARICAMENTI: list[Callable[[], object]] = []


class Command(BaseCommand):
    help = "Carica i dati iniziali mancanti, senza toccare quelli già presenti."

    def handle(self, *args, **options) -> None:
        with transaction.atomic():
            for carica in CARICAMENTI:
                carica()
        self.stdout.write(f"Dati iniziali: {len(CARICAMENTI)} caricamenti eseguiti.")
