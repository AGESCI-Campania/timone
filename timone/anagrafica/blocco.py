"""Un solo lavoro alla volta sull'identità delle persone: import, collegamenti, anonimizzazione."""

from django.db import connection

_CHIAVE = 7_103_001  # numero a scelta, uguale per tutti i processi di Timone


def blocca_anagrafica() -> None:
    """Dentro una transazione: aspetta chi sta già lavorando, poi tiene il blocco fino alla fine."""
    with connection.cursor() as cursore:
        cursore.execute("SELECT pg_advisory_xact_lock(%s)", [_CHIAVE])
