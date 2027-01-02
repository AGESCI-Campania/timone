"""Durata dei ruoli globali di Sestante: 4 ore nella sessione, 30 giorni fuori, 5 minuti per gli
aggiornamenti; e le protezioni dell'account, che non si sospendono mai (D-82)."""

import datetime
import time
from urllib.parse import quote

import pytest
from django.core.exceptions import ValidationError
from django.test import RequestFactory
from django.urls import reverse
from django.utils import timezone

from timone.accounts import collegamenti, inviti, permessi, ruoli
from timone.accounts.anonimizzazione import ha_ruoli
from timone.accounts.middleware import TOTP_ATTIVATO_QUI
from timone.accounts.models import InvitoSestante, RichiestaAccesso, User
from timone.accounts.ruoli import allinea_ruoli_globali
from timone.anagrafica import incarichi
from timone.anagrafica.models import TipoIncarico
from timone.core.impostazioni import conferma_ruoli
from timone.core.models import ReleaseGitHub, RichiestaAggiornamento
from timone.piattaforme import avvisi

pytestmark = pytest.mark.django_db

ORE_4, MINUTI_5 = 4 * 3600, 5 * 60
AGGIORNAMENTI = "/impostazioni/aggiornamenti/"
IMPERSONA, FINE = "/accessi/impersona/", "/accessi/impersona/fine/"


def pagina_di(tipo):
    return reverse("accounts:utenti") if tipo == "SEGRETERIA" else AGGIORNAMENTI


def letti(utente, **fa) -> User:
    User.objects.filter(pk=utente.pk).update(
        gruppi_letti_il=timezone.now() - datetime.timedelta(**fa)
    )
    return User.objects.get(pk=utente.pk)


def invecchia(client, secondi) -> None:
    """Come se l'ultimo passaggio da Sestante di questa sessione fosse di tanti secondi fa."""
    sessione = client.session
    prove = sessione.get("account_authentication_methods", [])
    sessione["account_authentication_methods"] = [{**p, "at": time.time() - secondi} for p in prove]
    if conservata := sessione.get("lettura_gruppi"):
        sessione["lettura_gruppi"] = [conservata[0], time.time() - secondi]
    sessione.save()


# --- Nella sessione: 4 ore e solo con Sestante --------------------------------------------


@pytest.mark.parametrize("tipo", ["ADMIN", "SEGRETERIA", "TECNICO"])
@pytest.mark.parametrize(
    ("secondi", "metodo", "stato"),
    [
        (ORE_4 - 60, "socialaccount", 200),
        (ORE_4 + 1, "socialaccount", 403),
        (0, "password", 403),
        (0, "mfa", 403),
    ],
)
def test_quattro_ore_e_solo_con_sestante(crea_utente, entra, tipo, secondi, metodo, stato):
    client = entra(crea_utente(tipo), secondi=secondi, metodo=metodo)
    assert client.get(pagina_di(tipo)).status_code == stato


def test_un_altro_fornitore_o_un_altro_utente_non_contano(crea_utente, entra):
    client = entra(crea_utente("SEGRETERIA"))
    for cambio in (
        {"account_authentication_methods": [
            {"method": "socialaccount", "provider": "altro", "at": time.time()}
        ]},
        {"account_authentication_methods_user": str(crea_utente("SEGRETERIA").pk)},
        {"account_authentication_methods": []},
    ):  # fmt: skip
        sessione = client.session
        prima = dict(sessione.items())
        sessione.update(cambio)
        sessione.save()
        assert client.get(pagina_di("SEGRETERIA")).status_code == 403
        sessione = client.session
        sessione.update(prima)
        sessione.save()
        assert client.get(pagina_di("SEGRETERIA")).status_code == 200


def test_senza_sessione_i_ruoli_globali_non_valgono(crea_utente):
    """Un utente letto dal database, fuori da una pagina: nel dubbio, niente permessi."""
    utente = User.objects.get(pk=crea_utente("ADMIN", "IRO").pk)
    assert permessi.ruoli(utente) == {"IRO"}
    assert permessi.ruoli_da_proteggere(utente) == {"ADMIN", "IRO"}


def test_i_ruoli_locali_non_scadono(crea_utente, entra):
    utente = letti(crea_utente("SEGRETERIA", "REDAZIONE_NEWSLETTER"), days=90)
    risposta = entra(utente, secondi=ORE_4 * 10).get("/")
    assert permessi.ruoli(risposta.wsgi_request.user) == {"REDAZIONE_NEWSLETTER"}


def test_il_superutente_di_emergenza_non_cambia(client, superutente_con_totp):
    client.force_login(superutente_con_totp, backend="timone.accounts.backends.EmergenzaBackend")
    sessione = client.session
    sessione[TOTP_ATTIVATO_QUI] = True
    sessione.save()
    assert client.get(reverse("accounts:utenti")).status_code == 200
    assert client.get(AGGIORNAMENTI).status_code == 200


def test_scaduto_lo_dice_e_riporta_a_sestante(crea_utente, entra, settings):
    settings.SOCIALACCOUNT_PROVIDERS = {"openid_connect": {"APPS": []}}
    pagina = pagina_di("SEGRETERIA")
    client = entra(crea_utente("SEGRETERIA"), secondi=ORE_4 + 1)
    for indirizzo, stato in ((pagina, 403), ("/", 200), ("/non-esiste/", 404)):
        risposta = client.get(indirizzo)
        testo = risposta.content.decode()
        assert risposta.status_code == stato and "tuo ruolo (Segreteria)" in testo
        assert f"/accounts/oidc/sestante/login/?next={quote(indirizzo, safe='')}" in testo
    testo = client.post(reverse("note_spese:nuovo_esterno"), {"nome": "A"}).content.decode()
    assert "non è stato salvato" in testo and 'login/?next=%2F" target="_blank"' in testo
    richiesta = RequestFactory().get("/")
    richiesta.path = "//evil.example/x"
    richiesta.user = User.objects.filter(ruoli__tipo="SEGRETERIA").first()
    assert conferma_ruoli(richiesta)["indirizzo"].endswith("?next=%2F")
    client = entra(crea_utente("SEGRETERIA"))
    assert "/accounts/oidc/sestante/login/" not in client.get("/").content.decode()
    client = entra(crea_utente(), secondi=ORE_4 + 1)
    testo = client.get(pagina).content.decode()
    assert "non può aprire" in testo and "/accounts/oidc/" not in testo


# --- Fuori dalla sessione: 30 giorni ------------------------------------------------------


@pytest.mark.parametrize(("giorni", "attivo"), [(29, True), (30, False), (None, False)])
def test_trenta_giorni(crea_utente, giorni, attivo):
    utente = crea_utente("SEGRETERIA", "ADMIN", "TECNICO", "IRO")
    if giorni is None:
        User.objects.filter(pk=utente.pk).update(gruppi_letti_il=None)
    else:
        letti(utente, days=giorni)
    utente = User.objects.get(pk=utente.pk)
    attesi = {"SEGRETERIA", "ADMIN", "TECNICO", "IRO"} if attivo else {"IRO"}
    assert set(utente.ruoli.attivi().values_list("tipo", flat=True)) == attesi
    assert {r.tipo for r in utente.ruoli.anche_sospesi() if not r.sospeso} == attesi
    assert utente.ruoli.anche_sospesi().count() == 4


def test_sospesi_niente_email_a_segreteria_amministratori_e_tecnici(crea_utente):
    from timone.note_spese.interfacce import piattaforma

    vecchia, segreteria = crea_utente("SEGRETERIA"), crea_utente("SEGRETERIA")
    vecchio, tecnico = crea_utente("ADMIN", "TECNICO"), crea_utente("TECNICO")
    letti(vecchia, days=31), letti(vecchio, days=31)
    assert inviti.segreteria() == [segreteria]
    assert piattaforma().utenti_segreteria() == [segreteria]
    assert avvisi.destinatari() == [tecnico]


def test_nelle_email_dello_scheduler_conta_solo_la_sospensione(crea_utente):
    utente = User.objects.get(pk=crea_utente("SEGRETERIA").pk)
    assert permessi.ruoli(permessi.fuori_sessione(utente)) == {"SEGRETERIA"}
    utente = permessi.fuori_sessione(letti(utente, days=31))
    assert permessi.ruoli(utente) == frozenset()


def test_segreteria_tutta_sospesa_avvisa_gli_amministratori(crea_utente):
    letti(crea_utente("SEGRETERIA"), days=31)
    admin = crea_utente("ADMIN")
    assert inviti.segreteria() == [admin]


def test_sospeso_torna_al_primo_accesso_con_sestante(crea_utente):
    utente = letti(crea_utente("SEGRETERIA"), days=31)
    ruolo = utente.ruoli.get()
    allinea_ruoli_globali(utente, ["segreteria"])
    assert list(User.objects.get(pk=utente.pk).ruoli.attivi()) == [ruolo]
    # Chi non è più nel gruppo lo perde, e non resta nemmeno da proteggere
    letti(utente, days=31)
    allinea_ruoli_globali(utente, [])
    assert not utente.ruoli.anche_sospesi().exists()


# --- Le protezioni dell'account non si sospendono -----------------------------------------


@pytest.fixture(params=["sospeso", "scaduto", "disattivato"])
def admin_debole(request, crea_utente) -> User:
    """Un amministratore che ora non può fare niente, ma resta un amministratore."""
    admin = crea_utente("ADMIN")
    if request.param == "sospeso":
        letti(admin, days=90)
    elif request.param == "disattivato":
        User.objects.filter(pk=admin.pk).update(is_active=False)
    return User.objects.get(pk=admin.pk)  # senza `lettura_gruppi`: scaduto nella sessione


def test_la_segreteria_non_entra_al_suo_posto(crea_utente, entra, admin_debole):
    segreteria = crea_utente("SEGRETERIA")
    assert permessi.rango_da_proteggere(admin_debole) > permessi.rango(segreteria)
    assert not permessi.puo_impersonare(segreteria, admin_debole)
    client = entra(segreteria)
    assert client.post(IMPERSONA, {"user_pk": admin_debole.pk}).status_code == 403


@pytest.mark.parametrize(
    "azione", ["scollega", "scollega_sestante", "disattiva", "riattiva", "email", "collega"]
)
def test_la_segreteria_non_ne_modifica_l_account(crea_utente, entra, admin_debole, azione):
    client = entra(crea_utente("SEGRETERIA"))
    indirizzo = reverse("accounts:utente", args=[admin_debole.pk])
    dati = {"azione": azione, "email": "altra@example.org"}
    assert client.post(indirizzo, dati).status_code == 403
    dopo = User.objects.get(pk=admin_debole.pk)
    assert (dopo.email, dopo.capo_id, dopo.is_active) == (
        admin_debole.email,
        admin_debole.capo_id,
        admin_debole.is_active,
    )
    assert entra(crea_utente("ADMIN")).get(indirizzo).context["gestibile"]


def test_la_segreteria_non_ne_sposta_il_capo_ne_usa_l_email(crea_utente, crea_capo, admin_debole):
    segreteria = crea_utente("SEGRETERIA")
    with pytest.raises(ValidationError, match="solo un amministratore"):
        collegamenti.collega(crea_utente(), admin_debole.capo, da=segreteria, sposta=True)
    User.objects.filter(pk=admin_debole.pk).update(capo=None)
    with pytest.raises(inviti.EmailGiaUsata):
        inviti.assicura_accesso(crea_capo(), admin_debole.email, richiesto_da=segreteria)


def test_la_segreteria_non_annulla_l_approvazione_di_un_amministratore(
    crea_utente, entra, admin_debole
):
    """Anche se l'account Sestante è stato dimenticato, e quindi risulta «mai entrato»."""
    richiesta = RichiestaAccesso.objects.create(
        tipo="ACCESSO",
        stato="APPROVATA",
        capo=admin_debole.capo,
        utente=admin_debole,
        email_accesso=admin_debole.email,
    )
    entra(crea_utente("SEGRETERIA")).post(
        reverse("accounts:richieste"), {"richiesta": richiesta.pk, "azione": "annulla"}
    )
    richiesta.refresh_from_db()
    assert richiesta.stato == "APPROVATA"
    assert User.objects.get(pk=admin_debole.pk).capo_id == admin_debole.capo_id


def test_togliere_un_ruolo_locale_non_revoca_l_invito_di_un_amministratore(
    crea_utente, admin_debole
):
    invito = InvitoSestante.objects.create(utente=admin_debole, motivo="RUOLO", stato="INVIATO")
    inviti.revoca_se_per_ruolo(admin_debole, revocato_da=crea_utente("SEGRETERIA"))
    invito.refresh_from_db()
    assert invito.stato == "INVIATO"


@pytest.mark.parametrize("tipo", ["TECNICO", "ADMIN"])
def test_il_tecnico_sospeso_resta_sopra_la_segreteria(crea_utente, tipo):
    bersaglio = letti(crea_utente(tipo), days=90)
    assert not permessi.puo_impersonare(crea_utente("SEGRETERIA"), bersaglio)
    assert permessi.puo_impersonare(crea_utente("ADMIN"), bersaglio)


def test_i_dati_di_chi_ha_un_ruolo_sospeso_restano(crea_utente):
    utente = letti(crea_utente("SEGRETERIA"), days=90)
    assert ha_ruoli(utente.capo)


def test_negli_elenchi_il_ruolo_sospeso_si_vede(crea_utente, entra):
    sospesa = letti(crea_utente("SEGRETERIA"), days=90)
    testo = entra(crea_utente("ADMIN")).get(reverse("accounts:utenti")).content.decode()
    assert sospesa.email in testo and "(sospeso)" in testo


# --- Impersonificazione -------------------------------------------------------------------


def test_impersonando_conta_la_sessione_di_chi_agisce(crea_utente, entra):
    """Entrare al posto di un altro e uscire non allunga e non azzera le 4 ore."""
    admin, segreteria = crea_utente("ADMIN"), crea_utente("SEGRETERIA")
    client = entra(admin, secondi=ORE_4 - 600)
    client.post(IMPERSONA, {"user_pk": segreteria.pk})
    assert client.get(reverse("accounts:utenti")).status_code == 200
    client.post(FINE)
    assert client.get(AGGIORNAMENTI).status_code == 200
    _, lettura = client.session["lettura_gruppi"]
    assert ORE_4 - 620 < time.time() - lettura < ORE_4 - 580
    invecchia(client, ORE_4 + 1)
    assert client.get(AGGIORNAMENTI).status_code == 403


def test_scadute_le_quattro_ore_finisce_anche_l_impersonificazione(crea_utente, entra):
    client = entra(crea_utente("SEGRETERIA"))
    client.post(IMPERSONA, {"user_pk": crea_utente().pk})
    invecchia(client, ORE_4 + 1)
    assert client.get("/").headers["Location"] == reverse("account_login")
    assert "_auth_user_id" not in client.session


def test_perso_un_ruolo_non_basta_quello_che_resta(crea_utente, entra):
    """Chi impersona ne ha ancora uno, ma non sufficiente per quella persona."""
    admin, iro, capo = crea_utente("ADMIN", "SEGRETERIA"), crea_utente("IRO"), crea_utente()
    for bersaglio, resta in ((capo, True), (iro, False)):
        client = entra(admin)
        client.post(IMPERSONA, {"user_pk": bersaglio.pk})
        assert client.get("/").status_code == 200
        admin.ruoli.filter(tipo="ADMIN").update(chiuso_il=timezone.now())
        assert (client.get("/").status_code == 200) is resta
        admin.ruoli.update(chiuso_il=None)


def test_impersonando_chi_ha_il_ruolo_sospeso_non_lo_si_usa(crea_utente, entra):
    sospesa = letti(crea_utente("SEGRETERIA"), days=31)
    client = entra(crea_utente("ADMIN"))
    client.post(IMPERSONA, {"user_pk": sospesa.pk})
    assert client.get("/").status_code == 200
    assert client.get(reverse("accounts:utenti")).status_code == 403


def test_il_superutente_usa_i_ruoli_altrui_e_torna(client, crea_utente, superutente_con_totp):
    client.force_login(superutente_con_totp, backend="timone.accounts.backends.EmergenzaBackend")
    sessione = client.session
    sessione[TOTP_ATTIVATO_QUI] = True
    sessione.save()
    client.post(IMPERSONA, {"user_pk": crea_utente("SEGRETERIA").pk})
    assert client.get(reverse("accounts:utenti")).status_code == 200
    client.post(FINE)
    assert client.get(AGGIORNAMENTI).status_code == 200


def test_la_lettura_conservata_vale_solo_per_chi_l_ha_fatta(crea_utente, entra):
    client = entra(crea_utente("SEGRETERIA"), metodo="password")
    sessione = client.session
    sessione["lettura_gruppi"] = [crea_utente("SEGRETERIA").pk, time.time()]
    sessione.save()
    assert client.get(reverse("accounts:utenti")).status_code == 403


# --- Nessuno si dà da solo un ruolo locale ------------------------------------------------


@pytest.mark.parametrize("impersonando", [False, True])
def test_nessuno_si_assegna_un_ruolo(crea_utente, impersonando):
    io, collega = crea_utente("SEGRETERIA"), crea_utente("SEGRETERIA")
    chi = io
    if impersonando:
        chi = crea_utente("SEGRETERIA")
        chi.utente_reale = io
    with pytest.raises(ValidationError, match="un'altra persona"):
        ruoli.assegna(io.capo, "REDAZIONE_NEWSLETTER", assegnato_da=chi)
    ruoli.assegna(io.capo, "REDAZIONE_NEWSLETTER", assegnato_da=collega)
    assert io.ruoli.filter(tipo="REDAZIONE_NEWSLETTER").count() == 1


@pytest.mark.parametrize("codice", ["IRO", "RR"])
def test_nessuno_si_da_un_incarico_che_porta_un_ruolo(crea_utente, codice):
    io, collega = crea_utente("SEGRETERIA"), crea_utente("SEGRETERIA")
    incarichi.carica_tipi_iniziali()
    tipo, oggi = TipoIncarico.objects.get(codice=codice), timezone.localdate()
    with pytest.raises(incarichi.IncaricoNonValido, match="un'altra persona"):
        incarichi.assegna(tipo, io.capo, oggi, None, io)
    suo = incarichi.assegna(tipo, io.capo, oggi, oggi, collega)
    with pytest.raises(incarichi.IncaricoNonValido, match="un'altra persona"):
        incarichi.cambia_fine(suo, None, io)
    incarichi.cambia_fine(suo, None, collega)
    incarichi.cambia_fine(suo, oggi, io)  # finire prima si può
    incarichi.assegna(TipoIncarico.objects.get(codice="PATTUGLIA"), io.capo, oggi, None, io)


# --- Aggiornamenti: 5 minuti --------------------------------------------------------------


@pytest.fixture
def cartella(settings, tmp_path):
    settings.AGGIORNAMENTI_DIR = tmp_path
    (tmp_path / "installato").touch()
    ReleaseGitHub.objects.create(pk=1, versione="v99.0.0")
    return tmp_path


@pytest.mark.parametrize("tipo", ["ADMIN", "TECNICO"])
@pytest.mark.parametrize(("secondi", "riesce"), [(MINUTI_5 - 30, True), (MINUTI_5 + 1, False)])
@pytest.mark.parametrize("azione", ["aggiorna", "annulla"])
def test_cinque_minuti_per_avviare_e_annullare(
    crea_utente, entra, cartella, tipo, secondi, riesce, azione
):
    client = entra(crea_utente(tipo))
    if azione == "annulla":
        client.post(AGGIORNAMENTI, {"azione": "aggiorna", "versione": "v99.0.0"})
        assert (cartella / "richiesta.json").exists()
    invecchia(client, secondi)
    testo = client.get(AGGIORNAMENTI).content.decode()
    assert (f'value="{azione}"' in testo) is riesce
    client.post(AGGIORNAMENTI, {"azione": azione, "versione": "v99.0.0"})
    if azione == "aggiorna":
        assert RichiestaAggiornamento.objects.exists() is riesce
    else:
        assert (RichiestaAggiornamento.objects.get().stato == "ANNULLATO") is riesce
        assert (cartella / "richiesta.json").exists() is not riesce


def test_dopo_un_impersonificazione_l_identita_va_riconfermata(crea_utente, entra, cartella):
    client = entra(crea_utente("ADMIN"))
    client.post(IMPERSONA, {"user_pk": crea_utente().pk})
    client.post(FINE)
    client.post(AGGIORNAMENTI, {"azione": "aggiorna", "versione": "v99.0.0"})
    assert not RichiestaAggiornamento.objects.exists()
