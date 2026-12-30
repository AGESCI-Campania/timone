"""Collegamento fra account e capo (D-66) e gestione degli account da parte della segreteria."""

from typing import Any

from allauth.account.models import EmailAddress
from allauth.socialaccount.models import SocialAccount
from django.core.exceptions import ValidationError
from django.db import transaction

from timone.anagrafica.models import Capo
from timone.core.storico import registra

from . import inviti
from .models import User
from .permessi import chi_agisce, puo_gestire
from .ruoli import sincronizza_ruoli_da_incarichi


def _collega(utente: User, capo: Capo, da: Any, descrizione: str) -> None:
    precedente = utente.capo_id
    utente.capo = capo
    utente.save(update_fields=["capo"])
    registra(
        "account.collegato",
        utente,
        utente=da,
        descrizione=descrizione,
        capo=capo.pk,
        capo_precedente=precedente,
    )
    sincronizza_ruoli_da_incarichi()


def collega_per_email(utente: User) -> bool:
    """Collegamento automatico: solo se l'email è di un unico capo attivo ancora senza account."""
    if utente.capo_id:
        return False
    capi = list(Capo.objects.attivi().filter(email__iexact=utente.email)[:2])
    if len(capi) != 1 or User.objects.filter(capo=capi[0]).exists():
        return False
    _collega(utente, capi[0], None, "Collegamento automatico per email")
    return True


@transaction.atomic
def collega(utente: User, capo: Capo, *, da: Any, sposta: bool = False) -> None:
    """Dalla segreteria. `sposta` toglie il capo all'account che lo aveva."""
    if utente.is_superuser:
        raise ValidationError("L'account di emergenza non si collega a un capo.")
    if utente.pk in chi_agisce(da):
        raise ValidationError("Il tuo collegamento lo deve cambiare un'altra persona.")
    if not Capo.objects.attivi().filter(pk=capo.pk).exists():
        raise ValidationError("Si può collegare solo un capo attivo.")
    altro = User.objects.select_for_update().filter(capo=capo).exclude(pk=utente.pk).first()
    if altro is not None:
        if not sposta:
            raise ValidationError(f"{capo.nome_completo} ha già un account: serve lo spostamento.")
        if altro.pk in chi_agisce(da):
            raise ValidationError("Il tuo collegamento lo deve cambiare un'altra persona.")
        if not puo_gestire(da, altro):
            raise ValidationError(
                f"L'account di {capo.nome_completo} lo può cambiare solo un amministratore."
            )
        scollega(altro, da=da)
    _collega(utente, capo, da, "Collegamento della segreteria")


@transaction.atomic
def scollega(utente: User, *, da: Any) -> None:
    if utente.capo_id is None:
        raise ValidationError("L'account non è collegato a un capo.")
    precedente, utente.capo = utente.capo_id, None
    utente.save(update_fields=["capo"])
    registra("account.scollegato", utente, utente=da, capo_precedente=precedente)
    sincronizza_ruoli_da_incarichi()


@transaction.atomic
def scollega_sestante(utente: User, *, da: Any) -> None:
    """Per chi ha rifatto l'account su Sestante: al prossimo accesso vale di nuovo l'email."""
    if not SocialAccount.objects.filter(user=utente).delete()[0]:
        raise ValidationError("L'account non è mai entrato con Sestante.")
    registra("account.sestante_scollegato", utente, utente=da)


@transaction.atomic
def imposta_attivo(utente: User, attivo: bool, *, da: Any) -> None:
    if utente.is_superuser or utente.pk in chi_agisce(da):
        raise ValidationError("Questo account non si può disattivare.")
    if utente.is_active == attivo:
        return
    utente.is_active = attivo
    utente.save(update_fields=["is_active"])
    registra("account.riattivato" if attivo else "account.disattivato", utente, utente=da)
    if not attivo:
        inviti.revoca(utente, revocato_da=da)


@transaction.atomic
def correggi_email(utente: User, email: str, *, da: Any) -> None:
    """Solo prima del primo accesso: poi l'email si cambia su Sestante. Riparte l'invito."""
    if utente.is_superuser or not inviti.mai_entrato(utente):
        raise ValidationError("L'email di chi è già entrato si cambia su Sestante.")
    email = User.objects.normalize_email(email)
    if User.objects.filter(email__iexact=email).exclude(pk=utente.pk).exists():
        raise ValidationError("Questa email è già di un altro account.")
    inviti.revoca(utente, revocato_da=da)
    utente.email = email
    utente.save(update_fields=["email"])
    EmailAddress.objects.filter(user=utente).delete()
    registra("account.email_corretta", utente, utente=da)
    inviti.rimanda(utente, richiesto_da=da)
