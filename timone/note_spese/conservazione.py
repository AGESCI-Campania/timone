"""Eliminazione di note, anticipi, giustificativi e IBAN scaduti (A-08). Non si può annullare.

Una nota e i suoi anticipi sono un documento solo: spariscono insieme, quando sono scaduti tutti.
"""

import datetime

from django.db import transaction
from django.db.models import Exists, OuterRef, Q, QuerySet
from django.utils import timezone

from timone.core.anno import inizio, primo_anno_documenti
from timone.core.storico import dimentica

from .compilazione import elimina_allegati
from .conti import anticipi_da_conservare, note_da_conservare
from .copie import cancella_copia
from .interfacce import piattaforma
from .models import Anticipo, LinkNota, NotaSpese, ProfiloPagamento

IBAN_ESTERNI = datetime.timedelta(days=731)  # due anni, per eccesso


def _senza_numero_scadute() -> Q:
    """Bozze mai inviate: conta l'anno scout in cui sono nate."""
    primo_giorno = timezone.make_aware(
        datetime.datetime.combine(inizio(primo_anno_documenti()), datetime.time())
    )
    return Q(numero__isnull=True, creata_il__lt=primo_giorno)


def note_scadute() -> QuerySet[NotaSpese]:
    inviate = Q(numero__isnull=False) & ~Q(pk__in=note_da_conservare().values("pk"))
    return NotaSpese.objects.filter(
        inviate | _senza_numero_scadute(),
        ~Exists(anticipi_da_conservare().filter(nota=OuterRef("pk"))),
    )


def _elimina_anticipo(anticipo: Anticipo) -> None:
    dimentica(anticipo)
    anticipo.autorizzazioni.all().delete()
    anticipo.delete()


def _elimina_nota(nota: NotaSpese) -> None:
    if nota.numero:
        cancella_copia(nota)
    for anticipo in nota.anticipi.select_for_update(of=("self",)).order_by("pk"):
        _elimina_anticipo(anticipo)
    dimentica(nota)
    elimina_allegati(nota.allegati.all())
    nota.autorizzazioni.all().delete()
    nota.delete()


@transaction.atomic
def _se_scaduta(pk: int) -> bool:
    """Ricontrolla con la riga bloccata: intanto può essere cambiata."""
    NotaSpese.objects.select_for_update(of=("self",)).filter(pk=pk).first()
    nota = note_scadute().filter(pk=pk).first()
    if nota is None:
        return False
    _elimina_nota(nota)
    return True


@transaction.atomic
def _anticipo_se_scaduto(pk: int) -> bool:
    Anticipo.objects.select_for_update(of=("self",)).filter(pk=pk).first()
    anticipo = _anticipi_scaduti().filter(pk=pk).first()
    if anticipo is None:
        return False
    _elimina_anticipo(anticipo)
    return True


def _anticipi_scaduti() -> QuerySet[Anticipo]:
    """Quelli senza nota: gli altri seguono la loro."""
    return Anticipo.objects.filter(nota=None).exclude(pk__in=anticipi_da_conservare().values("pk"))


def elimina_documenti_scaduti() -> int:
    note = [_se_scaduta(pk) for pk in list(note_scadute().values_list("pk", flat=True))]
    anticipi = [
        _anticipo_se_scaduto(pk) for pk in list(_anticipi_scaduti().values_list("pk", flat=True))
    ]
    return sum(note) + sum(anticipi)


def elimina_iban_scaduti() -> int:
    """L'IBAN proposto per le note nuove. Quello dentro i documenti ne segue la durata."""
    limite = timezone.now() - IBAN_ESTERNI
    recenti = [
        Exists(NotaSpese.objects.filter(esterno=OuterRef("esterno"), creata_il__gte=limite)),
        Exists(Anticipo.objects.filter(esterno=OuterRef("esterno"), creato_il__gte=limite)),
    ]
    quanti: int = ProfiloPagamento.objects.filter(
        Q(capo__in=piattaforma().capi_non_piu_censiti())
        | Q(~recenti[0], ~recenti[1], esterno__isnull=False, aggiornato_il__lt=limite)
    ).delete()[0]
    return quanti


def dimentica_capo(capo_id: int) -> None:
    """Quando un capo diventa anonimo: IBAN proposto e note mai inviate, che non sono documenti."""
    ProfiloPagamento.objects.filter(capo=capo_id).delete()
    LinkNota.objects.filter(nota__capo=capo_id, nota__numero__isnull=False).delete()
    for nota in NotaSpese.objects.select_for_update(of=("self",)).filter(
        capo=capo_id, numero__isnull=True
    ):
        _elimina_nota(nota)
