"""Dati di accesso che scadono: account, anche senza un capo, e richieste (A-08)."""

import datetime

from allauth.account.models import EmailAddress
from allauth.socialaccount.models import SocialAccount
from django.db import transaction
from django.db.models import Q, QuerySet
from django.utils import timezone

from timone.anagrafica.models import Capo
from timone.core.conservazione import un_anno_fa
from timone.core.models import IscrizionePush
from timone.core.storico import dimentica, registra

from .models import InvitoSestante, RichiestaAccesso, Ruolo, User
from .ruoli import chiudi_globali

DOMINIO_ANONIMO = "@timone.invalid"


def ha_ruoli(capo: Capo) -> bool:
    """Chi ha ancora un ruolo usa Timone: i suoi dati restano."""
    utente = User.objects.filter(capo=capo).first()
    return utente is not None and utente.ruoli.anche_sospesi().exists()


def anonimizza_account(capo: Capo) -> None:
    """La riga resta, perché lo storico e i documenti vi puntano; spariscono i dati personali."""
    RichiestaAccesso.objects.filter(capo=capo).delete()
    utente = User.objects.select_for_update().filter(capo=capo).first()
    if utente is not None:
        _togli_dati(utente)


def _togli_dati(utente: User) -> None:
    EmailAddress.objects.filter(user=utente).delete()
    SocialAccount.objects.filter(user=utente).delete()
    InvitoSestante.objects.filter(utente=utente).delete()
    IscrizionePush.objects.filter(utente=utente).delete()
    RichiestaAccesso.objects.filter(utente=utente).delete()
    if utente.foto:
        utente.foto.delete(save=False)
    utente.email = f"anonimo-{utente.pk}{DOMINIO_ANONIMO}"
    utente.first_name = utente.last_name = utente.email_avvisi = utente.email_avvisi_in_attesa = ""
    utente.foto_impronta = ""
    utente.gruppi_letti_il = None
    utente.is_active = False
    utente.save()


SENZA_ACCESSI = datetime.timedelta(days=731)  # 24 mesi, per eccesso


def account_scaduti() -> QuerySet[User]:
    """Account senza un capo, per esempio di chi ha lasciato la segreteria.

    I ruoli dati da Sestante non contano: Timone li ricalcola solo a un accesso, quindi a chi non
    entra più resterebbero per sempre.
    """
    limite = timezone.now() - SENZA_ACCESSI
    ruoli = Ruolo.objects.attivi().exclude(origine=Ruolo.Origine.SESTANTE)
    return (
        User.objects.filter(capo=None, is_superuser=False)
        .filter(Q(last_login__lt=limite) | Q(last_login=None, date_joined__lt=limite))
        .exclude(email__endswith=DOMINIO_ANONIMO)
        .exclude(pk__in=ruoli.values("utente"))
    )


@transaction.atomic
def _se_scaduto(pk: int) -> bool:
    """Ricontrolla con la riga bloccata: intanto può essere entrato."""
    User.objects.select_for_update(of=("self",)).filter(pk=pk).first()
    utente = account_scaduti().filter(pk=pk).first()
    if utente is None:
        return False
    chiudi_globali(utente, "nessun accesso da 24 mesi")
    _togli_dati(utente)
    registra("account.anonimizzato", utente, descrizione="Dati personali eliminati")
    return True


def anonimizza_account_scaduti() -> int:
    return sum(_se_scaduto(pk) for pk in list(account_scaduti().values_list("pk", flat=True)))


@transaction.atomic
def elimina_richieste_vecchie() -> int:
    """Quelle già decise, da dodici mesi. Chi aspetta una risposta resta in coda."""
    vecchie = RichiestaAccesso.objects.filter(decisa_il__lt=un_anno_fa())
    quante = 0
    for richiesta in vecchie.select_for_update(of=("self",)):
        dimentica(richiesta)
        richiesta.delete()
        quante += 1
    return quante
