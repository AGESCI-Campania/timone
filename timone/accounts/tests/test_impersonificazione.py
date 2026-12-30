import pytest
from django.urls import reverse

from timone.accounts.middleware import TOTP_ATTIVATO_QUI
from timone.accounts.models import Ruolo, User
from timone.accounts.permessi import puo_impersonare
from timone.core.models import Storico
from timone.core.storico import registra

pytestmark = pytest.mark.django_db
INIZIO, FINE = "/accessi/impersona/", "/accessi/impersona/fine/"


def _chi(client) -> int:
    return int(client.session["_auth_user_id"])


@pytest.mark.parametrize(
    ("attore", "bersaglio", "atteso"),
    [
        ("SEGRETERIA", None, True),
        ("SEGRETERIA", "INCARICATO_CDC", True),
        ("SEGRETERIA", "SEGRETERIA", True),
        ("SEGRETERIA", "IRO", False),  # verifica e autorizzazione restano di persone diverse
        ("SEGRETERIA", "RR", False),
        ("SEGRETERIA", "ADMIN", False),
        ("ADMIN", "IRO", True),
        ("ADMIN", "ADMIN", True),
        ("IRO", None, False),
        ("RR", None, False),
        (None, None, False),
    ],
)
def test_ranghi(crea_utente, attore, bersaglio, atteso):
    from timone.centri.models import CentroDiCosto

    centro = CentroDiCosto.objects.create(codice="X", nome="X")
    chi = crea_utente(*([attore] if attore else []))
    verso = crea_utente(*([bersaglio] if bersaglio else []), centro=centro)
    assert puo_impersonare(chi, verso) is atteso


def test_mai_il_superutente_ne_i_disattivati_ne_se_stessi(entra, crea_utente, superutente_con_totp):
    admin, spento = crea_utente("ADMIN"), crea_utente()
    spento.is_active = False
    spento.save()
    client = entra(admin)
    for bersaglio in (superutente_con_totp, spento, admin):
        assert client.post(INIZIO, {"user_pk": bersaglio.pk}).status_code == 403
        assert _chi(client) == admin.pk


def test_giro_completo(entra, crea_utente):
    segreteria, capo = crea_utente("SEGRETERIA"), crea_utente()
    client = entra(segreteria)
    assert client.get(INIZIO).status_code == 405
    client.post(INIZIO, {"user_pk": capo.pk})
    assert _chi(client) == capo.pk
    pagina = client.get("/")
    assert "Stai usando Timone al posto di" in pagina.content.decode()
    # Nello storico: l'utente impersonato e chi agisce davvero
    voce = registra("prova", utente=pagina.wsgi_request.user)
    assert (voce.utente, voce.utente_reale) == (capo, segreteria)
    # Vale solo ciò che può fare il capo
    assert client.get(reverse("accounts:utenti")).status_code == 403
    client.post(FINE)
    assert _chi(client) == segreteria.pk
    assert "Stai usando Timone" not in client.get("/").content.decode()
    azioni = Storico.objects.filter(azione__startswith="impersonificazione")
    assert {(v.azione, v.utente_id) for v in azioni} == {
        ("impersonificazione.inizio", segreteria.pk),
        ("impersonificazione.fine", segreteria.pk),
    }
    assert client.post(FINE).status_code == 302  # niente da chiudere


def test_niente_impersonificazione_annidata(entra, crea_utente):
    admin, segreteria, capo = crea_utente("ADMIN"), crea_utente("SEGRETERIA"), crea_utente()
    client = entra(admin)
    client.post(INIZIO, {"user_pk": segreteria.pk})
    assert client.post(INIZIO, {"user_pk": capo.pk}).status_code == 403
    assert _chi(client) == segreteria.pk


@pytest.mark.parametrize("revoca", ["ruolo", "account"])
def test_perso_il_ruolo_finisce_subito(entra, crea_utente, revoca):
    segreteria, capo = crea_utente("SEGRETERIA"), crea_utente()
    client = entra(segreteria)
    client.post(INIZIO, {"user_pk": capo.pk})
    if revoca == "ruolo":
        Ruolo.objects.filter(utente=segreteria).delete()
    else:
        User.objects.filter(pk=segreteria.pk).update(is_active=False)
    assert client.get("/").headers["Location"] == "/accounts/login/"
    assert "_auth_user_id" not in client.session


def test_scelte_personali_bloccate(entra, crea_utente):
    segreteria, capo = crea_utente("SEGRETERIA"), crea_utente()
    client = entra(segreteria)
    client.post(INIZIO, {"user_pk": capo.pk})
    client.post(reverse("accounts:profilo"), {"azione": "email", "email": "altra@example.org"})
    capo.refresh_from_db()
    assert capo.email_avvisi_in_attesa == ""
    risposta = client.post(reverse("accounts:push_iscrivi"), "{}", content_type="application/json")
    assert risposta.status_code == 403


def test_il_superutente_torna_senza_rifare_il_codice(client, crea_utente, superutente_con_totp):
    client.force_login(superutente_con_totp, backend="timone.accounts.backends.EmergenzaBackend")
    sessione = client.session
    sessione[TOTP_ATTIVATO_QUI] = True
    sessione.save()
    client.post(INIZIO, {"user_pk": crea_utente("ADMIN").pk})
    assert TOTP_ATTIVATO_QUI not in client.session
    client.post(FINE)
    assert client.get("/django-admin/").status_code == 200
