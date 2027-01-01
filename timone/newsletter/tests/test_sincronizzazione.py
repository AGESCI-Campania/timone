"""Iscritti e disiscrizioni: la regola è che un disiscritto non torna mai (D-52)."""

import datetime

import httpx
import pytest
from django.core.exceptions import ValidationError
from django.utils import timezone

from timone.anagrafica.anonimizzazione import anonimizza
from timone.anagrafica.incarichi import carica_tipi_iniziali
from timone.anagrafica.models import Capo, ImportAnagrafica, Incarico, TipoIncarico
from timone.newsletter import iscritti, services, sincronizzazione
from timone.newsletter.etichette import NOSTRE
from timone.newsletter.models import (
    Allineamento,
    AppOneSignal,
    Escluso,
    EsitoCapo,
    Invio,
    Iscritto,
    Rimozione,
)
from timone.organizzazione.models import Gruppo, Zona

pytestmark = pytest.mark.django_db
S = Iscritto.Stato


@pytest.fixture
def incarichi(db):
    """I tipi di incarico regionale che carica `dati_iniziali`."""
    carica_tipi_iniziali()


@pytest.fixture(autouse=True)
def mai_reiscritto(servizi):
    """In fondo a ogni prova: nessuna creazione per un indirizzo che OneSignal conosceva già, e
    nessuna richiesta che parli dello stato di iscrizione."""
    yield
    for finto in servizi.values():
        assert finto.reiscritte == []
        for metodo, percorso, corpo in finto.richieste:
            assert "/subscriptions" not in percorso
            assert "enabled" not in str(corpo) and "notification_types" not in str(
                corpo if "export" not in percorso else ""
            )
            if "subscriptions" in corpo:
                assert metodo == "POST" and percorso.endswith("/users")


# --- Iscritti nuovi --------------------------------------------------------------------


def test_a_onesignal_vanno_solo_email_identificativo_ed_etichette(
    incarichi, app, onesignal, aggiorna, crea_capo
):
    capo = crea_capo(nome="Mario", cognome="Inventato", email="Mario@Example.org")
    Incarico.objects.create(
        capo=capo, tipo=TipoIncarico.objects.get(codice="IRO"), dal=timezone.localdate()
    )
    aggiorna(app)
    [corpo] = [c for c in onesignal.fatte("POST", "/users") if "mario@" in str(c)]
    iscritto = Iscritto.objects.get(email="mario@example.org")
    assert corpo == {
        "identity": {"external_id": str(iscritto.identificativo)},
        "properties": {
            "tags": {
                "zona": "ZONA PROVA",
                "gruppo": "Z0001",
                "branca": "Adulti",
                "anno": str(capo.censimento.anno_scout),
                "incarico": "IRO",
            }
        },
        "subscriptions": [{"type": "Email", "token": "mario@example.org"}],
    }
    assert iscritto.stato == S.PRESENTE and iscritto.capo == capo
    for vietato in ("Mario", "Inventato", capo.codice_socio):
        assert vietato not in str(onesignal.richieste)
    assert len(NOSTRE) == 5


def test_ripetere_non_cambia_nulla(app, onesignal, aggiorna, crea_capo):
    crea_capo()
    aggiorna(app)
    prima = len(onesignal.scritture)
    aggiorna(app)
    assert len(onesignal.scritture) == prima


def test_chi_non_ha_dato_il_consenso_resta_fuori(app, onesignal, aggiorna, crea_capo):
    capo = crea_capo(email="no@example.org")
    capo.codice_valido.censimenti.update(consenso_2a=False)
    aggiorna(app)
    assert onesignal.di("no@example.org") is None


def test_senza_allineamento_non_si_scrive_nulla(crea_app, servizi, crea_capo, segretaria):
    crea_capo()
    app = crea_app(allineata=False)
    sincronizzazione.aggiorna_newsletter()
    assert servizi[str(app.app_id)].richieste == []
    with pytest.raises(ValidationError):
        services.aggiorna_adesso(app, utente=segretaria)


def test_app_sospesa_ferma(app, onesignal, crea_capo, amministratore):
    crea_capo()
    services.imposta_attiva(app, False, utente=amministratore)
    sincronizzazione.aggiorna_newsletter()
    assert onesignal.richieste == []


def test_dopo_un_import_si_aggiorna_da_sola(app, onesignal, aggiorna, crea_capo):

    aggiorna(app)
    assert sincronizzazione.aggiorna_newsletter() == 0
    crea_capo(email="nuovo@example.org")
    ImportAnagrafica.objects.create(stato="CONFERMATO", concluso_il=timezone.now(), impronta="x")
    assert sincronizzazione.aggiorna_newsletter() == 1
    assert onesignal.di("nuovo@example.org")


# --- Indirizzi già noti e disiscritti -------------------------------------------------------


def test_un_indirizzo_gia_noto_si_adotta_senza_ricrearlo(app, onesignal, aggiorna, crea_capo):
    capo = crea_capo(email="noto@example.org")
    onesignal.aggiungi("noto@example.org", external_id=capo.codice_socio, tags={"zona": "Vecchia"})
    aggiorna(app)
    persona = onesignal.di("noto@example.org")
    assert "noto@" not in str(onesignal.fatte("POST", "/users"))
    # L'identificativo di prima poteva essere il codice socio: ora è quello casuale
    assert persona.external_id == str(Iscritto.objects.get(email="noto@example.org").identificativo)
    assert persona.tags["zona"] == "ZONA PROVA"


def test_un_disiscritto_su_onesignal_non_si_tocca(app, onesignal, aggiorna, crea_capo):
    capo = crea_capo(email="basta@example.org")
    onesignal.aggiungi("basta@example.org", disiscritta=True)
    aggiorna(app)
    assert onesignal.di("basta@example.org").disiscritta
    assert Escluso.objects.get(capo=capo).fonte == Escluso.Fonte.CONTROLLO
    assert "basta@" not in str(onesignal.scritture)


def test_un_disiscritto_non_torna_nemmeno_cancellato_o_con_altro_indirizzo(
    app, onesignal, aggiorna, crea_capo
):
    capo = crea_capo(email="basta@example.org")
    aggiorna(app)
    onesignal.di("basta@example.org").disiscritta = True
    aggiorna(app)
    # Su OneSignal qualcuno lo cancella: per il servizio è un indirizzo mai visto
    onesignal.persone.remove(onesignal.di("basta@example.org"))
    aggiorna(app)
    assert onesignal.di("basta@example.org") is None
    capo.email = "altro@example.org"
    capo.save()
    aggiorna(app)
    assert onesignal.di("altro@example.org") is None
    # Ricompare con un'altra persona e un'altra grafia
    crea_capo(email="BASTA@example.org")
    aggiorna(app)
    assert onesignal.di("basta@example.org") is None


def test_disiscrizione_mentre_si_aggiunge(app, onesignal, aggiorna, crea_capo, monkeypatch):
    """L'avviso arriva dopo la lettura dell'elenco e prima della creazione: vince lui."""
    crea_capo(email="corsa@example.org")
    vero = sincronizzazione._Aggiornamento._crea

    def crea(self, iscritto, fuori):
        if iscritto.email == "corsa@example.org":
            iscritti.escludi(self.app, [iscritto.email], Escluso.Fonte.AVVISO)
        vero(self, iscritto, fuori)

    monkeypatch.setattr(sincronizzazione._Aggiornamento, "_crea", crea)
    aggiorna(app)
    assert onesignal.di("corsa@example.org") is None
    assert Iscritto.objects.get(email="corsa@example.org").stato == S.DISISCRITTO


def test_risposta_persa_non_si_ricrea(app, onesignal, aggiorna, crea_capo):
    """La creazione è arrivata, la risposta no; intanto la persona si disiscrive."""

    Capo.objects.update(email="")
    crea_capo(email="persa@example.org")
    onesignal.guasti["POST", "/users"] = ["arrivata ma senza risposta"]
    aggiorna(app)
    assert Iscritto.objects.get().stato == S.INCERTO
    onesignal.di("persa@example.org").disiscritta = True
    aggiorna(app)
    assert Iscritto.objects.get().stato == S.DISISCRITTO
    assert len(onesignal.fatte("POST", "/users")) == 1


def test_richiesta_mai_arrivata_si_riprova_dopo(app, onesignal, aggiorna, crea_capo):

    Capo.objects.update(email="")
    crea_capo(email="riprova@example.org")
    onesignal.guasti["POST", "/users"] = [httpx.ConnectError("x")]
    aggiorna(app)
    aggiorna(app)  # troppo presto: potrebbe solo non vedersi ancora
    assert len(onesignal.fatte("POST", "/users")) == 1
    Iscritto.objects.update(tentato_il=timezone.now() - datetime.timedelta(hours=2))
    aggiorna(app)
    assert onesignal.di("riprova@example.org")


def test_la_disiscrizione_vale_solo_per_quella_app(
    crea_app, servizi, aggiorna, crea_giovane, crea_capo
):
    giovani, capi = crea_app("RS"), crea_app("CAPI")
    crea_giovane(1, email="grande@example.org")
    aggiorna(giovani)
    servizi[str(giovani.app_id)].di("grande@example.org").disiscritta = True
    aggiorna(giovani)
    crea_capo(email="grande@example.org")  # nel frattempo è diventato capo
    aggiorna(capi)
    assert not servizi[str(capi.app_id)].di("grande@example.org").disiscritta
    # Fra i Rover non torna, nemmeno con un nuovo import
    servizi[str(giovani.app_id)].persone.clear()
    Iscritto.objects.filter(app=giovani).delete()
    aggiorna(giovani)
    assert servizi[str(giovani.app_id)].di("grande@example.org") is None


def test_disiscritto_mentre_aspetta_lo_spostamento(
    crea_app, servizi, aggiorna, crea_giovane, segretaria
):
    capi, giovani = crea_app("CAPI", allineata=False), crea_app("RS")
    qui = servizi[str(capi.app_id)]
    crea_giovane(1, email="rover@example.org")
    qui.aggiungi("rover@example.org")
    AppOneSignal.objects.filter(pk=giovani.pk).update(attiva=False)
    pronto = services.chiedi_allineamento(capi, utente=segretaria)
    sincronizzazione.aggiorna_newsletter()
    capi.refresh_from_db()
    services.conferma_allineamento(capi, pronto.pk, etichette=[], sposta=True, utente=segretaria)
    qui.di("rover@example.org").disiscritta = True
    sincronizzazione.aggiorna_newsletter()
    assert Escluso.objects.get().vale_per_tutte
    AppOneSignal.objects.filter(pk=giovani.pk).update(attiva=True)
    aggiorna(giovani)
    assert servizi[str(giovani.app_id)].di("rover@example.org") is None


def test_tolto_a_mano_da_onesignal_non_si_rimette(app, onesignal, aggiorna, crea_capo):
    crea_capo(email="tolto@example.org")
    aggiorna(app)
    Iscritto.objects.update(presente_dal=timezone.now() - datetime.timedelta(days=3))
    onesignal.persone.remove(onesignal.di("tolto@example.org"))
    aggiorna(app)
    aggiorna(app)
    assert onesignal.di("tolto@example.org") is None
    assert Iscritto.objects.get(email="tolto@example.org").stato == S.ASSENTE


def test_con_un_elenco_incompleto_ci_si_ferma(app, onesignal, aggiorna, crea_capo, segretaria):
    for _ in range(20):
        crea_capo()
    aggiorna(app)
    Iscritto.objects.update(presente_dal=timezone.now() - datetime.timedelta(days=3))
    onesignal.persone = onesignal.persone[:5]
    crea_capo(email="nuovo@example.org")
    aggiorna(app)
    assert app.da_confermare and "guasto" in app.problema
    assert onesignal.di("nuovo@example.org") is None
    services.procedi(app, utente=segretaria)
    sincronizzazione.aggiorna_newsletter()
    app.refresh_from_db()
    assert not app.da_confermare and not app.confermato
    assert onesignal.di("nuovo@example.org")
    assert Iscritto.objects.filter(stato=S.ASSENTE).count() > 5


# --- Etichette e uscite ---------------------------------------------------------------------------


def test_chi_non_rinnova_resta_ma_esce_dai_segmenti(app, onesignal, aggiorna, crea_capo):
    capo = crea_capo(email="ex@example.org")
    aggiorna(app)
    capo.attivo = False
    capo.save()
    aggiorna(app)
    tags = onesignal.di("ex@example.org").tags
    assert "branca" not in tags and tags["anno"] == str(capo.censimento.anno_scout)
    # Un non attivo che OneSignal non ha mai visto non si aggiunge
    crea_capo(email="mai@example.org", attivo=False)
    aggiorna(app)
    assert onesignal.di("mai@example.org") is None


def test_cambio_di_gruppo_e_di_indirizzo(app, onesignal, aggiorna, crea_capo):
    capo = crea_capo(email="prima@example.org")
    aggiorna(app)
    zona = Zona.objects.create(nome="COSTA, MARE")
    nuovo = Gruppo.objects.create(ordinale="Z0002", nome="PROVA 2", zona=zona)
    capo.codice_valido.censimenti.update(gruppo=nuovo)
    aggiorna(app)
    assert onesignal.di("prima@example.org").tags["zona"] == "COSTA MARE"
    capo.email = "dopo@example.org"
    capo.save()
    aggiorna(app)
    assert onesignal.di("prima@example.org") is None and onesignal.di("dopo@example.org")


def test_troppe_uscite_insieme_aspettano_conferma(app, onesignal, aggiorna, crea_capo, segretaria):
    capi = [crea_capo() for _ in range(10)]
    aggiorna(app)
    for capo in capi:
        capo.email = ""
        capo.save()
    aggiorna(app)
    assert app.da_confermare and onesignal.fatte("DELETE") == []
    assert sincronizzazione.aggiorna_newsletter() == 0  # aspetta, non riprova di continuo
    services.procedi(app, utente=segretaria)
    sincronizzazione.aggiorna_newsletter()
    assert len(onesignal.fatte("DELETE")) == 10


def test_controllo_notturno_anche_se_fermo(app, onesignal, aggiorna, crea_capo):
    for _ in range(10):
        crea_capo(email=f"n{_}@example.org")
    restano = crea_capo(email="resta@example.org")
    aggiorna(app)

    Capo.objects.filter(email__startswith="n").update(email="")
    onesignal.di("resta@example.org").disiscritta = True
    aggiorna(app)
    assert app.da_confermare
    assert Escluso.objects.filter(capo=restano).exists()


# --- Indirizzi di più persone -----------------------------------------------------------------------


def test_indirizzo_condiviso(incarichi, app, onesignal, aggiorna, crea_capo, segretaria):
    uno = crea_capo(email="casa@example.org")
    due = crea_capo(email="Casa@example.org")
    aggiorna(app)
    assert Iscritto.objects.filter(email="casa@example.org", da_scegliere=False).count() == 1
    # Ora i dati sono diversi: ciò che c'è resta com'è finché la segreteria non sceglie
    Incarico.objects.create(
        capo=due, tipo=TipoIncarico.objects.get(codice="RR"), dal=timezone.localdate()
    )
    aggiorna(app)
    iscritto = Iscritto.objects.get(email="casa@example.org")
    assert iscritto.da_scegliere and "incarico" not in onesignal.di("casa@example.org").tags
    services.scegli(app, iscritto.pk, due.pk, utente=segretaria)
    aggiorna(app)
    assert onesignal.di("casa@example.org").tags["incarico"] == "RR"
    iscritto.refresh_from_db()
    assert iscritto.capo == due and not iscritto.da_scegliere
    # Si disiscrive l'indirizzo: restano fuori tutte e due le persone
    onesignal.di("casa@example.org").disiscritta = True
    aggiorna(app)
    assert set(Escluso.objects.values_list("capo", flat=True)) == {uno.pk, due.pk}


def test_indirizzo_condiviso_nuovo_aspetta_la_scelta(app, onesignal, aggiorna, crea_capo):
    crea_capo(email="casa@example.org")
    crea_capo(email="casa@example.org", attivo=False)
    aggiorna(app)
    assert onesignal.di("casa@example.org") is None


# --- Conservazione ----------------------------------------------------------------------------------


def test_anonimizzare_un_capo_lo_mette_in_coda(app, onesignal, aggiorna, crea_capo):
    capo = crea_capo(email="scaduto@example.org")
    aggiorna(app)
    invio = Invio.objects.create(app=app, messaggio_id="m", nome="x", inviato_il=timezone.now())
    EsitoCapo.objects.create(invio=invio, capo=capo, aperto=True)
    capo.attivo = False
    capo.save()
    prima = len(onesignal.richieste)
    assert anonimizza(capo)
    assert len(onesignal.richieste) == prima  # nessuna chiamata dentro la transazione
    assert not Iscritto.objects.filter(email="scaduto@example.org").exists()
    assert not EsitoCapo.objects.exists()
    assert "scaduto" not in str(list(Rimozione.objects.values()))
    aggiorna(app)
    assert onesignal.di("scaduto@example.org") is None


def test_di_un_disiscritto_scaduto_resta_solo_l_impronta(app, onesignal, aggiorna, crea_capo):
    capo = crea_capo(email="scaduto@example.org")
    aggiorna(app)
    onesignal.di("scaduto@example.org").disiscritta = True
    aggiorna(app)
    capo.attivo = False
    capo.save()
    assert anonimizza(capo)
    aggiorna(app)
    escluso = Escluso.objects.get()
    assert escluso.capo is None and "scaduto" not in escluso.impronta
    crea_capo(email="scaduto@example.org")
    aggiorna(app)
    assert onesignal.di("scaduto@example.org") is None


def test_anonimizzare_chi_condivide_l_indirizzo(app, onesignal, aggiorna, crea_capo):
    uno = crea_capo(email="casa@example.org")
    due = crea_capo(email="casa@example.org")
    aggiorna(app)
    uno.attivo = False
    uno.save()
    assert anonimizza(uno)
    aggiorna(app)
    assert Iscritto.objects.get(email="casa@example.org").capo == due
    assert onesignal.di("casa@example.org")


def test_giovane_cancellato_esce(crea_app, servizi, aggiorna, crea_giovane):
    app = crea_app("RS")
    giovani = [crea_giovane(n) for n in range(8)]
    aggiorna(app)
    finto = servizi[str(app.app_id)]
    assert finto.di("rs0@example.com").tags["branca"] == "Branca R/S"
    for giovane in giovani[:7]:
        giovane.delete()
    aggiorna(app)  # dati scaduti: non serve la conferma, anche se sono tanti
    assert len(finto.persone) == 1 and not app.da_confermare


def test_sotto_i_16_anni_mai(crea_app, servizi, aggiorna, crea_giovane):
    app = crea_app("RS")
    crea_giovane(1, data_nascita=timezone.localdate() - datetime.timedelta(days=365 * 15))
    aggiorna(app)
    assert servizi[str(app.app_id)].persone == []


# --- Allineamento iniziale ------------------------------------------------------------------------------


def test_allineamento_completo(crea_app, servizi, aggiorna, crea_capo, crea_giovane, segretaria):
    capi, giovani = crea_app("CAPI", allineata=False), crea_app("RS")
    qui, di_la = servizi[str(capi.app_id)], servizi[str(giovani.app_id)]
    crea_capo(email="capo@example.org")
    crea_giovane(1, email="rover@example.org")
    crea_giovane(2, email="rover-stop@example.org")
    qui.aggiungi("capo@example.org", tags={"Nome": "Tizio", "utile": "1", "zona": "Vecchia"})
    qui.aggiungi("rover@example.org", tags={"Nome": "Caio"})
    qui.aggiungi("rover-stop@example.org", disiscritta=True)
    qui.aggiungi("ignoto@example.org", tags={"zona": "ZONA PROVA", "branca": "Adulti"})

    AppOneSignal.objects.filter(pk=giovani.pk).update(attiva=False)  # per ora
    services.chiedi_allineamento(capi, utente=segretaria)
    with pytest.raises(ValidationError):
        services.chiedi_allineamento(capi, utente=segretaria)
    sincronizzazione.aggiorna_newsletter()
    pronto = Allineamento.objects.get()
    assert pronto.stato == "PRONTO" and qui.scritture == []
    assert Escluso.objects.count() == 1  # subito, prima della conferma
    assert pronto.etichette == {"Nome": 2, "utile": 1}
    assert {r["email"]: r["tipo"] for r in pronto.righe} == {
        "rover@example.org": "spostare",
        "rover-stop@example.org": "spostare",
        "ignoto@example.org": "sconosciuti",
    }

    capi.refresh_from_db()
    services.conferma_allineamento(
        capi, pronto.pk, etichette=["Nome", "inventata"], sposta=True, utente=segretaria
    )
    pronto.refresh_from_db()
    assert pronto.righe == []
    # Il rover resta finché non è arrivato nella sua app; il disiscritto si toglie subito
    sincronizzazione.aggiorna_newsletter()
    assert qui.di("rover@example.org") and qui.di("rover-stop@example.org") is None
    AppOneSignal.objects.filter(pk=giovani.pk).update(attiva=True)
    aggiorna(giovani)
    aggiorna(capi)
    assert qui.di("rover@example.org") is None and di_la.di("rover@example.org")
    assert di_la.di("rover-stop@example.org") is None

    assert qui.di("capo@example.org").tags["utile"] == "1"
    assert "Nome" not in qui.di("capo@example.org").tags
    # Lo sconosciuto resta, ma senza etichette che lo farebbero entrare nei segmenti
    assert qui.di("ignoto@example.org").tags == {}
    assert capi.etichette_vecchie == ["Nome"]


def test_allineamento_annullato_e_scaduto(crea_app, servizi, segretaria):
    app = crea_app(allineata=False)
    servizi[str(app.app_id)].aggiungi("ignoto@example.org")
    primo = services.chiedi_allineamento(app, utente=segretaria)
    sincronizzazione.aggiorna_newsletter()
    services.annulla_allineamento(app, utente=segretaria)
    primo.refresh_from_db()
    assert primo.stato == "ANNULLATO" and primo.righe == []
    with pytest.raises(ValidationError):
        services.conferma_allineamento(app, primo.pk, etichette=[], sposta=False, utente=segretaria)
    secondo = services.chiedi_allineamento(app, utente=segretaria)
    sincronizzazione.aggiorna_newsletter()
    Allineamento.objects.filter(pk=secondo.pk).update(
        pronto_il=timezone.now() - datetime.timedelta(days=8)
    )
    sincronizzazione.pulisci()
    secondo.refresh_from_db()
    assert secondo.stato == "ANNULLATO" and secondo.righe == []


# --- Errori ----------------------------------------------------------------------------------------------


def test_errore_di_onesignal_si_segnala_senza_dati(app, onesignal, aggiorna, crea_capo, caplog):
    crea_capo(email="dato@example.org")
    onesignal.guasti["POST", "/csv_export"] = [httpx.Response(401, json={"errors": ["dato@"]})]
    aggiorna(app)
    assert "chiave" in app.problema and app.riprova_dal > timezone.now()
    assert onesignal.scritture == []
    assert sincronizzazione.aggiorna_newsletter() == 0
    assert "dato@" not in caplog.text and "os_v2" not in caplog.text + app.problema


def test_errore_imprevisto_non_scrive_dati_nel_log(app, aggiorna, crea_capo, caplog, monkeypatch):
    def rotto(app):
        raise RuntimeError("dato@example.org")

    monkeypatch.setattr(sincronizzazione, "prepara", rotto)
    aggiorna(app)
    assert "RuntimeError" in caplog.text and "dato@" not in caplog.text
    assert "imprevisto" in app.problema


def test_un_rifiuto_non_ferma_gli_altri(app, onesignal, aggiorna, crea_capo):
    capi = [crea_capo(email=f"c{n}@example.org") for n in range(3)]
    aggiorna(app)
    for capo in capi:
        capo.attivo = False
        capo.save()
    iscritto = Iscritto.objects.get(email="c0@example.org")
    fine = str(iscritto.identificativo)
    onesignal.guasti["PATCH", fine] = [httpx.Response(400, json={})]
    aggiorna(app)
    assert "1" in app.problema and app.riprova_dal is None and app.in_attesa_dal is None
    assert "branca" not in onesignal.di("c2@example.org").tags
    aggiorna(app)
    assert app.problema == "" and "branca" not in onesignal.di("c0@example.org").tags


def test_rimozione_rifiutata_resta_in_coda(app, onesignal, aggiorna, crea_capo):
    capo = crea_capo(email="via@example.org")
    aggiorna(app)
    capo.email = ""
    capo.save()
    fine = str(Iscritto.objects.get(email="via@example.org").identificativo)
    onesignal.guasti["DELETE", fine] = [httpx.Response(409, json={})]
    aggiorna(app)
    assert app.rimozioni.filter(fatta_il__isnull=True).count() == 1 and app.problema
    aggiorna(app)
    assert onesignal.di("via@example.org") is None and app.problema == ""
