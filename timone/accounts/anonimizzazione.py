"""Che cosa succede all'account quando un capo diventa anonimo (A-08)."""

from allauth.account.models import EmailAddress
from allauth.socialaccount.models import SocialAccount

from timone.anagrafica.models import Capo
from timone.core.models import IscrizionePush

from .models import InvitoSestante, RichiestaAccesso, User


def ha_ruoli(capo: Capo) -> bool:
    """Chi ha ancora un ruolo usa Timone: i suoi dati restano."""
    utente = User.objects.filter(capo=capo).first()
    return utente is not None and utente.ruoli.attivi().exists()


def anonimizza_account(capo: Capo) -> None:
    """La riga resta, perché lo storico e i documenti vi puntano; spariscono i dati personali."""
    RichiestaAccesso.objects.filter(capo=capo).delete()
    utente = User.objects.select_for_update().filter(capo=capo).first()
    if utente is None:
        return
    EmailAddress.objects.filter(user=utente).delete()
    SocialAccount.objects.filter(user=utente).delete()
    InvitoSestante.objects.filter(utente=utente).delete()
    IscrizionePush.objects.filter(utente=utente).delete()
    RichiestaAccesso.objects.filter(utente=utente).delete()
    if utente.foto:
        utente.foto.delete(save=False)
    utente.email = f"anonimo-{utente.pk}@timone.invalid"
    utente.first_name = utente.last_name = utente.email_avvisi = utente.email_avvisi_in_attesa = ""
    utente.foto_impronta = ""
    utente.is_active = False
    utente.save()
