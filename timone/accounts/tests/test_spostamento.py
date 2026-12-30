"""Spostare un capo toglie il collegamento a un altro account: serve poterlo gestire (D-07)."""

import pytest
from django.core.exceptions import ValidationError

from timone.accounts import collegamenti

pytestmark = pytest.mark.django_db


def test_la_segreteria_non_toglie_il_capo_a_un_amministratore(crea_utente):
    segreteria, admin, altro = crea_utente("SEGRETERIA"), crea_utente("ADMIN"), crea_utente()
    altro.capo = None
    altro.save()
    capo = admin.capo
    with pytest.raises(ValidationError):
        collegamenti.collega(altro, capo, da=segreteria, sposta=True)
    admin.refresh_from_db()
    assert admin.capo == capo
    collegamenti.collega(altro, capo, da=crea_utente("ADMIN"), sposta=True)
    altro.refresh_from_db()
    assert altro.capo == capo
