"""Eliminazione degli eventi scaduti con bilanci, documenti e capicampo (A-08)."""

import datetime

from django.db import transaction
from django.db.models import ProtectedError, Q, QuerySet
from django.utils import timezone

from timone.core.anno import inizio, primo_anno_documenti
from timone.core.file_privati import elimina_file_dopo
from timone.core.storico import dimentica
from timone.eventi.models import DelegaEvento, Evento

from .models import Bilancio


def primo_giorno() -> datetime.datetime:
    """Ciò che è finito prima è scaduto da dieci anni."""
    giorno = inizio(primo_anno_documenti())
    return timezone.make_aware(datetime.datetime.combine(giorno, datetime.time()))


def _recente(prefisso: str = "") -> Q:
    """Conta la data più tarda fra evento e invio del bilancio; senza date, la creazione."""
    limite = primo_giorno()
    fine, dal, creato = (f"{prefisso}{c}" for c in ("al", "dal", "creato_il"))
    return (
        Q(**{f"{fine}__gte": limite.date()})
        | Q(**{f"{dal}__gte": limite.date()})
        | Q(**{f"{fine}__isnull": True, f"{dal}__isnull": True, f"{creato}__gte": limite})
    )


def bilanci_da_conservare() -> QuerySet[Bilancio]:
    return Bilancio.objects.filter(
        _recente("evento__") | Q(inviato_il__gte=primo_giorno()), inviato_il__isnull=False
    )


def eventi_scaduti() -> QuerySet[Evento]:
    return Evento.objects.exclude(_recente()).exclude(
        pk__in=bilanci_da_conservare().values("evento")
    )


@transaction.atomic
def _elimina(pk: int) -> None:
    evento = Evento.objects.select_for_update().get(pk=pk)
    for documento in evento.documenti_bilancio.all():  # type: ignore[attr-defined]
        dimentica(documento)
        elimina_file_dopo(documento.file)
        documento.delete()
    DelegaEvento.objects.filter(capocampo__evento=evento).delete()
    evento.capicampo.all().delete()  # type: ignore[attr-defined]
    dimentica(evento)
    evento.delete()


def elimina_eventi_scaduti() -> int:
    quanti = 0
    for pk in list(eventi_scaduti().values_list("pk", flat=True)):
        try:
            _elimina(pk)
        except ProtectedError:  # una nota o un anticipo durano di più: si riprova domani
            continue
        quanti += 1
    return quanti
