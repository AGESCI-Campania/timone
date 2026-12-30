"""Regole di creazione, accensione e aggiornamento delle liste, con un Google finto."""

import datetime
import logging

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.utils import timezone

from timone.anagrafica.models import ImportAnagrafica
from timone.core.management.commands.scheduler import LAVORI
from timone.gruppi_google import aggiornamento, services
from timone.gruppi_google.client import MANAGER, MEMBER, OWNER, ErroreGoogle
from timone.gruppi_google.models import Escluso, Iscritto, MailingList, Turno
from timone.pubblici import services as pubblici
from timone.pubblici.models import Pubblico

from .conftest import CASELLA

pytestmark = pytest.mark.django_db
INDIRIZZO = "capi-tutti@example.org"


@pytest.fixture
def giovani(segretaria):
    return Pubblico.objects.create(nome="Rover", destinatari="RS")


def nuova(pubblico, utente, **campi):
    dati = {"nome": "Prova", "indirizzo": "capi-prova@example.org", "pubblico": pubblico}
    return services.crea(MailingList(**{**dati, **campi}), utente=utente)


def persone(google, indirizzo=INDIRIZZO):
    return {i for i, ruolo in google.membri_di(indirizzo).items() if ruolo == MEMBER}


# --- Creare ----------------------------------------------------------------------


@pytest.mark.parametrize(
    "indirizzo",
    [
        "tutti@example.org",
        "rs-tutti@example.org",
        "eg-tutti@example.org",
        "capi-tutti@example.com",
        "capi_tutti@example.org",
        "capi-@example.org",
        CASELLA,
    ],
)
def test_indirizzi_non_ammessi_per_i_capi(tutti, segretaria, indirizzo):
    with pytest.raises(ValidationError):
        nuova(tutti, segretaria, indirizzo=indirizzo)


@pytest.mark.parametrize("prefisso", ["zona", "gruppo", "incarico", "capi"])
def test_prefissi_dei_capi(tutti, segretaria, prefisso):
    assert nuova(tutti, segretaria, indirizzo=f"{prefisso}-x@example.org").pk


def test_rover_e_scolte_solo_avvisi_e_prefisso_proprio(giovani, segretaria):
    with pytest.raises(ValidationError, match="cominciare"):
        nuova(giovani, segretaria)
    with pytest.raises(ValidationError, match="avvisi"):
        nuova(giovani, segretaria, indirizzo="rs-x@example.org", profilo="DISCUSSIONE")
    assert nuova(giovani, segretaria, indirizzo="rs-x@example.org").minori


def test_un_pubblico_in_uso_non_si_elimina(lista, tutti, segretaria, crea_utente):
    with pytest.raises(ValidationError):
        pubblici.elimina(tutti, utente=segretaria)
    assert not pubblici.puo_modificare(crea_utente("REDAZIONE_NEWSLETTER"), tutti)
    assert pubblici.puo_modificare(segretaria, tutti)


def test_solo_la_segreteria(lista, tutti, crea_utente, google):
    redazione = crea_utente("REDAZIONE_NEWSLETTER")
    for azione in (
        lambda: nuova(tutti, redazione),
        lambda: services.anteprima(lista, utente=redazione),
        lambda: services.spegni(lista, utente=redazione),
        lambda: services.rimuovi(lista, utente=redazione),
        lambda: services.righe_membri(lista, utente=redazione),
        lambda: services.escludi(lista, "capo", 1, utente=redazione),
        lambda: services.controlla_collegamento(utente=redazione),
    ):
        with pytest.raises(PermissionDenied):
            azione()
    assert google.diario == []


# --- Accendere ---------------------------------------------------------------------


def test_anteprima_non_scrive_e_poi_nasce_il_gruppo(lista, capi, google, segretaria, accendi):
    vista = services.anteprima(lista, utente=segretaria)
    # Ai sei capi si aggiunge la segretaria, che è un capo anche lei
    assert vista.stato == "NUOVO" and len(vista.entrano) == 7
    assert google.scritture == [] and Iscritto.objects.count() == 0
    accendi(lista)
    assert {c.email for c in capi} <= persone(google) and len(persone(google)) == 7
    assert google.membri_di(INDIRIZZO)[CASELLA] == OWNER
    assert ("aggiungi", CASELLA, OWNER, "NONE") in google.diario
    # Impostazioni prima di qualsiasi membro
    assert [c[0] for c in google.scritture][:3] == ["crea", "imposta", "aggiungi"]
    valori = google.valori[INDIRIZZO]
    assert valori["whoCanPostMessage"] == "ALL_MANAGERS_CAN_POST"
    assert valori["replyTo"] == "REPLY_TO_SENDER"
    assert valori["includeInGlobalAddressList"] == "false"
    assert valori["whoCanJoin"] == "INVITED_CAN_JOIN"
    esito = lista.esiti.get()
    assert (esito.riuscito, esito.entrati, esito.usciti) == (True, 7, 0)
    assert lista.aggiornata_il and lista.in_attesa_dal is None


def test_profilo_discussione(tutti, capi, segretaria, google, accendi):
    accendi(nuova(tutti, segretaria, profilo="DISCUSSIONE"))
    valori = google.valori["capi-prova@example.org"]
    assert valori["messageModerationLevel"] == "MODERATE_NON_MEMBERS"
    assert valori["replyTo"] == "REPLY_TO_LIST"


def test_la_conferma_vale_solo_per_quell_elenco(lista, capi, google, segretaria, crea_capo):
    vista = services.anteprima(lista, utente=segretaria)
    crea_capo()
    with pytest.raises(ValidationError, match="cambiato"):
        services.accendi(lista, vista.firma, utente=segretaria)
    lista.refresh_from_db()
    assert not lista.accesa and google.scritture == []


def test_senza_configurazione_non_si_accende(lista, segretaria, settings, google):
    settings.GRUPPI_PROPRIETARIO = ""
    with pytest.raises(ValidationError, match="proprietaria"):
        services.anteprima(lista, utente=segretaria)
    settings.GRUPPI_PROPRIETARIO = "segreteria@example.com"
    with pytest.raises(ValidationError, match="dominio"):
        services.anteprima(lista, utente=segretaria)
    settings.GRUPPI_PROPRIETARIO, settings.GRUPPI_SERVICE_ACCOUNT_JSON = CASELLA, ""
    with pytest.raises(ValidationError, match="collegato"):
        services.anteprima(lista, utente=segretaria)
    MailingList.objects.update(accesa=True)
    assert aggiornamento.aggiorna_liste() == 0 and google.diario == []


def test_indirizzo_occupato(lista, capi, google, segretaria):
    google.nasce(INDIRIZZO)
    vista = services.anteprima(lista, utente=segretaria)
    assert vista.stato == "OCCUPATO" and not vista.confermabile
    with pytest.raises(ValidationError):
        services.accendi(lista, vista.firma, utente=segretaria)


def test_indirizzo_di_una_persona_scoperto_dopo(lista, capi, google, accendi):
    google.persone.add(INDIRIZZO)
    accendi(lista)
    assert not lista.accesa and "già usato" in lista.problema and lista.mai_accesa


def test_risposta_persa_alla_creazione(lista, capi, google, accendi, aggiorna):
    crea = google.crea

    def perde(*dati):
        google.guasti.clear()
        crea(*dati, "", MailingList.objects.get().segno)
        raise ErroreGoogle("Google non risponde.")

    google.guasti["crea"] = perde
    accendi(lista)
    assert lista.accesa and not lista.gruppo_id and lista.riprova_dal
    aggiorna(lista)
    assert lista.gruppo_id and len(google.elenco) == 1 and len(persone(google)) == 7


# --- Gruppi già esistenti --------------------------------------------------------------


def test_adottare_un_gruppo(tutti, capi, google, segretaria, crea_capo, accendi):
    ex = crea_capo(anno=2000)
    gruppo = google.nasce("vecchia.lista@example.org")
    for indirizzo in (capi[0].email, ex.email, "estraneo@example.com"):
        google.metti(gruppo.id, indirizzo)
    google.metti(gruppo.id, "gestore@example.com", MANAGER)
    google.metti(gruppo.id, "padrone@example.com", OWNER)
    lista = nuova(tutti, segretaria, indirizzo=gruppo.indirizzo, adottata=True)
    prima = dict(google.valori[gruppo.indirizzo])
    vista = services.anteprima(lista, utente=segretaria)
    assert [indirizzo for _, indirizzo in vista.escono] == [ex.email]
    assert vista.impostazioni and vista.proprietario_nuovo and len(vista.entrano) == 6
    accendi(lista)
    membri = google.membri_di(gruppo.indirizzo)
    assert ex.email not in membri
    assert membri["estraneo@example.com"] == MEMBER
    assert membri["gestore@example.com"] == MANAGER
    assert membri["padrone@example.com"] == membri[CASELLA] == OWNER
    # Senza conferma esplicita le impostazioni non si toccano
    assert google.valori[gruppo.indirizzo] == prima


def test_adottare_con_le_impostazioni(tutti, capi, google, segretaria, accendi):
    google.nasce("vecchia@example.org")
    lista = nuova(tutti, segretaria, indirizzo="vecchia@example.org", adottata=True)
    accendi(lista, cambia_impostazioni=True)
    assert google.valori["vecchia@example.org"]["whoCanJoin"] == "INVITED_CAN_JOIN"


def test_adottare_con_minorenni_vuole_le_impostazioni(giovani, google, segretaria):
    google.nasce("vecchia@example.org")
    lista = nuova(giovani, segretaria, indirizzo="vecchia@example.org", adottata=True)
    vista = services.anteprima(lista, utente=segretaria)
    with pytest.raises(ValidationError, match="impostazioni"):
        services.accendi(lista, vista.firma, utente=segretaria)


def test_adottare_un_gruppo_che_non_c_e(tutti, google, segretaria):
    lista = nuova(tutti, segretaria, indirizzo="manca@example.org", adottata=True)
    assert services.anteprima(lista, utente=segretaria).stato == "ASSENTE"


# --- Aggiornare ---------------------------------------------------------------------------


def test_uscite_per_ultime(lista, capi, google, accendi, aggiorna, crea_capo):
    accendi(lista)
    google.diario.clear()
    nuovo = crea_capo()
    capi[0].attivo = False
    capi[0].save()
    aggiorna(lista)
    azioni = [c[:2] for c in google.scritture]
    assert azioni == [("aggiungi", nuovo.email), ("togli", capi[0].email)]


def test_oltre_il_venti_per_cento_si_ferma(
    lista, capi, google, accendi, aggiorna, segretaria, crea_capo, monkeypatch
):
    for _ in range(3):
        crea_capo()  # con la segretaria fanno dieci
    accendi(lista)
    avvisi = []
    monkeypatch.setattr(aggiornamento, "avvisa", lambda utenti, avviso: avvisi.append(avviso))
    for capo in capi[:2]:
        capo.attivo = False
        capo.save()
    aggiorna(lista)  # due su dieci: proprio il 20%, si procede
    assert len(persone(google)) == 8 and not lista.da_riconfermare
    for capo in capi[2:4]:
        capo.attivo = False
        capo.save()
    google.diario.clear()
    nuovo = crea_capo()
    aggiorna(lista)  # due su otto: 25%
    assert lista.da_riconfermare and "2 membri su 8" in lista.problema
    assert google.scritture == [] and nuovo.email not in persone(google)
    aggiorna(lista)
    assert len(avvisi) == 1  # un avviso solo
    accendi(lista)
    assert not lista.da_riconfermare and lista.problema == ""
    assert len(persone(google)) == 7 and nuovo.email in persone(google)


def test_la_conferma_non_copre_altre_uscite(lista, capi, google, accendi, segretaria):
    accendi(lista)
    for capo in capi[:2]:
        capo.attivo = False
        capo.save()
    vista = services.anteprima(lista, utente=segretaria)
    MailingList.objects.update(da_riconfermare=True)
    lista.refresh_from_db()
    services.accendi(lista, vista.firma, utente=segretaria)
    capi[2].attivo = False
    capi[2].save()
    aggiornamento.aggiorna_liste()
    lista.refresh_from_db()
    assert lista.da_riconfermare and len(persone(google)) == 7


def test_chi_esce_da_solo_non_viene_rimesso(lista, capi, google, accendi, aggiorna, segretaria):
    accendi(lista)
    via = capi[0]
    google.esce(lista.gruppo_id, via.email)
    aggiorna(lista)
    escluso = Escluso.objects.get()
    assert escluso.capo == via and escluso.motivo == "USCITO"
    assert via.email not in repr(Escluso.objects.values())
    via.email = "nuova@example.org"
    via.save()
    aggiorna(lista)
    assert not {"nuova@example.org", via.email} & persone(google)
    services.riammetti(lista, escluso.pk, utente=segretaria)
    aggiorna(lista)
    assert "nuova@example.org" in persone(google)
    assert Escluso.objects.get().riammesso_da == segretaria


def test_spariti_in_massa_non_diventano_esclusi(lista, capi, google, accendi, aggiorna):
    accendi(lista)
    for capo in capi:
        google.esce(lista.gruppo_id, capo.email)
    aggiorna(lista)
    assert lista.da_riconfermare and not Escluso.objects.exists()


def test_escludere_dalla_segreteria(lista, capi, google, accendi, segretaria):
    accendi(lista)
    services.escludi(lista, "capo", capi[0].pk, utente=segretaria)
    aggiornamento.aggiorna_liste()
    assert capi[0].email not in persone(google)
    capi[0].email = "altra@example.org"
    capi[0].save()
    lista.refresh_from_db()
    services.aggiorna_adesso(lista, utente=segretaria)
    aggiornamento.aggiorna_liste()
    assert "altra@example.org" not in persone(google)
    with pytest.raises(ValidationError):
        services.escludi(lista, "giovane", capi[1].pk, utente=segretaria)


def test_chi_e_aggiunto_a_mano_resta(lista, capi, google, accendi, aggiorna):
    accendi(lista)
    google.metti(lista.gruppo_id, "amica@example.com")
    aggiorna(lista)
    assert "amica@example.com" in persone(google) and not lista.problema


def test_grafie_dello_stesso_gmail(lista, crea_capo, google, accendi, aggiorna):
    capo = crea_capo(email="nome.cognome@gmail.com")
    accendi(lista)
    capo.email = "nomecognome+scout@gmail.com"
    capo.save()
    google.diario.clear()
    aggiorna(lista)
    assert "nome.cognome@gmail.com" in persone(google)
    assert not [c for c in google.diario if c[0] in ("aggiungi", "togli")]


def test_indirizzo_rifiutato(lista, capi, google, accendi, aggiorna):
    google.rifiutati.add(capi[0].email)
    accendi(lista)
    assert lista.esiti.get().rifiutati == 1 and lista.iscritti.get(rifiutato=True)
    aggiorna(lista)
    assert lista.problema == "" and not Escluso.objects.exists()


def test_errore_di_google_si_riprova(lista, capi, google, accendi):
    google.guasti["aggiungi"] = ErroreGoogle("Google non risponde.")
    accendi(lista)
    assert lista.accesa and lista.problema == "Google non risponde." and lista.in_attesa_dal
    google.guasti.clear()
    google.diario.clear()
    aggiornamento.aggiorna_liste()
    assert google.diario == []  # non subito
    MailingList.objects.update(riprova_dal=timezone.now())
    aggiornamento.aggiorna_liste()
    lista.refresh_from_db()
    assert lista.problema == "" and len(persone(google)) == 7


def test_gruppo_sparito_non_rinasce_da_solo(lista, capi, google, accendi, aggiorna):
    accendi(lista)
    google.sparisce(lista.gruppo_id)
    aggiorna(lista)
    assert "non c'è più" in lista.problema and not google.elenco


def test_spegnere_ferma_a_meta(lista, capi, google, segretaria, accendi):
    def spegne(indirizzo, ruolo, consegna):
        if ruolo == MEMBER:
            google.guasti.clear()
            services.spegni(lista, utente=segretaria)

    google.guasti["aggiungi"] = spegne
    accendi(lista)
    assert not lista.accesa and len(persone(google)) == 1
    google.diario.clear()
    aggiornamento.aggiorna_liste()
    assert google.diario == []


def test_un_solo_aggiornamento_alla_volta(lista, capi, google, segretaria, accendi):
    turno = aggiornamento.prendi_turno()
    assert turno and aggiornamento.prendi_turno() is None
    accendi(lista)
    assert google.scritture == [] and lista.in_attesa_dal
    # Il processo che teneva il turno è morto: scaduto, passa a un altro
    Turno.objects.update(fino_al=timezone.now())
    assert aggiornamento.aggiorna_liste() == 1
    assert not aggiornamento.rinnova_turno(turno)
    assert aggiornamento.prendi_turno()


# --- Quando ----------------------------------------------------------------------------------


def _tranquilla(lista):
    """Come se l'ultimo aggiornamento fosse di ieri sera e il controllo della notte fatto."""
    ieri = timezone.now() - datetime.timedelta(hours=20)
    MailingList.objects.filter(pk=lista.pk).update(
        ultimo_giro_il=ieri, controllata_il=timezone.localdate()
    )
    Pubblico.objects.update(aggiornato_il=ieri - datetime.timedelta(hours=1))


def test_si_aggiorna_dopo_un_import(lista, capi, google, accendi):
    accendi(lista)
    _tranquilla(lista)
    assert aggiornamento.aggiorna_liste() == 0
    imp = ImportAnagrafica.objects.create(stato="ANTEPRIMA")
    assert aggiornamento.aggiorna_liste() == 0
    ImportAnagrafica.objects.filter(pk=imp.pk).update(
        stato="CONFERMATO", concluso_il=timezone.now()
    )
    assert aggiornamento.aggiorna_liste() == 1


def test_si_aggiorna_se_cambia_il_pubblico(lista, tutti, capi, google, accendi, segretaria):
    accendi(lista)
    _tranquilla(lista)
    tutti.refresh_from_db()
    pubblici.salva(tutti, utente=segretaria)
    assert aggiornamento.aggiorna_liste() == 1


def test_controllo_della_notte(lista, capi, google, accendi, monkeypatch):
    accendi(lista)
    _tranquilla(lista)
    MailingList.objects.update(controllata_il=timezone.localdate() - datetime.timedelta(days=1))
    google.valori[INDIRIZZO]["whoCanJoin"] = "ANYONE_CAN_JOIN"
    vera = timezone.localtime

    def alle(ora):
        monkeypatch.setattr(timezone, "localtime", lambda *a, **k: vera(*a, **k).replace(hour=ora))

    alle(2)
    assert aggiornamento.aggiorna_liste() == 0
    alle(3)
    assert aggiornamento.aggiorna_liste() == 1
    assert google.valori[INDIRIZZO]["whoCanJoin"] == "INVITED_CAN_JOIN"
    assert aggiornamento.aggiorna_liste() == 0


def test_i_lavori_sono_nello_scheduler():
    nomi = {lavoro.__name__ for lavoro in LAVORI}
    assert {
        "aggiorna_liste",
        "avvisa_scadenze",
        "distruggi_scadute",
        "scarta_file_vecchi",
        "scarta_anteprime_vecchie",
    } <= nomi


# --- Rover e Scolte, log -------------------------------------------------------------------------


def test_liste_separate(lista, giovani, capi, crea_giovane, google, segretaria, accendi, aggiorna):
    uno = crea_giovane(1)
    crea_giovane(2, anno_scout=2000)  # non censito quest'anno
    crea_giovane(3, data_nascita=timezone.localdate() - datetime.timedelta(days=365 * 15))
    crea_giovane(4, attivo=False)
    rs = nuova(giovani, segretaria, indirizzo="rs-tutti@example.org")
    accendi(lista)
    accendi(rs)
    assert persone(google, "rs-tutti@example.org") == {uno.email}
    assert uno.email not in persone(google)
    altro = Pubblico.objects.create(nome="Altri", destinatari="CAPI")
    with pytest.raises(ValidationError, match="non può diventare"):
        services.modifica(
            rs,
            nome=rs.nome,
            indirizzo=rs.indirizzo,
            profilo=rs.profilo,
            pubblico=altro,
            utente=segretaria,
        )


def test_nessun_indirizzo_nei_log_e_negli_esiti(lista, capi, google, accendi, caplog):
    caplog.set_level(logging.DEBUG)

    def guasto(indirizzo, *altro):
        raise RuntimeError(f"errore con {indirizzo}")

    google.guasti["aggiungi"] = guasto
    accendi(lista)
    assert "RuntimeError" in caplog.text and "@" not in caplog.text
    assert "@" not in lista.problema + lista.esiti.get().messaggio
    caplog.clear()

    def lavoro():
        raise RuntimeError("persona@example.org")

    aggiornamento.senza_traccia(lavoro)()
    assert "RuntimeError" in caplog.text and "@" not in caplog.text


def test_rimuovere_lascia_il_gruppo(lista, capi, google, accendi, segretaria):
    accendi(lista)
    with pytest.raises(ValidationError, match="spegni"):
        services.rimuovi(lista, utente=segretaria)
    services.spegni(lista, utente=segretaria)
    services.rimuovi(lista, utente=segretaria)
    assert not MailingList.objects.exists() and google.elenco
    assert "elimina" not in {c[0] for c in google.diario}
