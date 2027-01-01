"""Nome e cognome di chi entra con Sestante (issue 14)."""

import importlib

import pytest
from allauth.socialaccount.models import SocialAccount, SocialLogin
from django.apps import apps

from timone.accounts.adapters import TimoneSocialAccountAdapter
from timone.accounts.models import User

migrazione = importlib.import_module("timone.accounts.migrations.0004_cognome_ripetuto")


@pytest.mark.parametrize(
    ("dati", "atteso"),
    [
        ({"first_name": "Anna Rossi", "name": "Anna Rossi"}, "Anna Rossi"),
        ({"first_name": "Anna", "last_name": "Rossi", "name": "Anna Rossi"}, "Anna Rossi"),
        ({"first_name": "Anna Maria", "name": "Anna Maria De Rossi"}, "Anna Maria De Rossi"),
        ({"first_name": "Anna"}, "Anna"),
    ],
)
def test_il_cognome_non_si_ripete(dati, atteso):
    accesso = SocialLogin(user=User(), account=SocialAccount(provider="sestante", extra_data={}))
    utente = TimoneSocialAccountAdapter().populate_user(
        None, accesso, {"email": "anna@example.org", **dati}
    )
    assert utente.get_full_name() == atteso


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("nome", "cognome", "atteso"),
    [
        ("Anna Rossi", "Rossi", "Anna"),
        ("Anna De Rossi", "De Rossi", "Anna"),
        ("Anna Maria", "Rossi", "Anna Maria"),
        ("Anna", "", "Anna"),
    ],
)
def test_la_migrazione_corregge_solo_i_doppi(nome, cognome, atteso):
    utente = User.objects.create_user("anna@example.org", first_name=nome, last_name=cognome)
    migrazione.correggi(apps, None)
    utente.refresh_from_db()
    assert (utente.first_name, utente.last_name) == (atteso, cognome)
