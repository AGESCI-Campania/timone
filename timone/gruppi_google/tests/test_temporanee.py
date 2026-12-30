"""Liste temporanee di Esploratori e Guide: file, scadenza, distruzione."""

import datetime

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.base import ContentFile
from django.utils import timezone

from timone.core.models import Storico
from timone.eventi import services as eventi
from timone.eventi.models import Evento
from timone.gruppi_google import aggiornamento, services, temporanee
from timone.gruppi_google.client import ErroreGoogle
from timone.gruppi_google.models import (
    Escluso,
    FileRagazzi,
    Iscritto,
    ListaDistrutta,
    MailingList,
    RagazzoInLista,
)
from timone.gruppi_google.ragazzi_xlsx import COLONNE, FileNonValido, leggi, modello

from .conftest import riga, xlsx

INDIRIZZO = "eg-campetti@example.org"


def archivio():
    return FileRagazzi._meta.get_field("file").storage


def scade(lista, giorni=40):
    MailingList.objects.filter(pk=lista.pk).update(
        data_chiusura=timezone.localdate() - datetime.timedelta(days=giorni)
    )


# --- Lettore -----------------------------------------------------------------------


def test_il_modello_si_rilegge():
    lettura = leggi(modello())
    assert lettura.righe == [] and lettura.anomalie == []


def test_lettura_e_anomalie():
    lettura = leggi(
        xlsx(
            riga(1, email=" EG1@Example.com ", squadriglia=""),
            riga(2, email="sbagliata"),
            riga(3, sesso="x"),
            riga(4, reparto=""),
            riga(5, codice_socio="abc"),
            riga(6),
            riga(6, nome="Doppia"),
        )
    )
    (buona,) = lettura.righe
    assert (buona.email, buona.sesso, buona.codice_socio) == ("eg1@example.com", "F", "7000001")
    assert [n for n, _ in lettura.anomalie] == [3, 4, 5, 6, 7, 8]
    assert "@" not in repr(lettura.anomalie)


@pytest.mark.parametrize(
    "contenuto",
    [
        b"",
        b"non un file",
        xlsx(riga(1), colonne=tuple(COLONNE)[:-1]),
        xlsx(riga(1), colonne=(*COLONNE, "Codice fiscale")),
        xlsx(riga(1), colonne=(*COLONNE, "Email")),
    ],
)
def test_file_non_validi(contenuto):
    with pytest.raises(FileNonValido):
        leggi(contenuto)


@pytest.mark.parametrize(
    ("chiusura", "distruzione"),
    [
        ((2027, 1, 15), (2027, 2, 15)),
        ((2027, 1, 31), (2027, 2, 28)),
        ((2027, 12, 31), (2028, 1, 31)),
    ],
)
def test_un_mese_dopo(chiusura, distruzione):
    attesa = datetime.date(*distruzione)
    assert temporanee.data_distruzione(datetime.date(*chiusura)) == attesa


# --- File e date -----------------------------------------------------------------------


@pytest.mark.django_db
def test_solo_prefisso_avvisi_e_data_futura(temporanea, segretaria):
    def prova(**campi):
        dati = {
            "nome": "Altra",
            "indirizzo": "eg-altra@example.org",
            "evento": temporanea.evento,
            "data_chiusura": timezone.localdate() + datetime.timedelta(days=1),
        }
        return services.crea(MailingList(**{**dati, **campi}), utente=segretaria)

    for campi in (
        {"indirizzo": "capi-altra@example.org"},
        {"profilo": "DISCUSSIONE"},
        {"data_chiusura": timezone.localdate()},
        {"data_chiusura": None},
    ):
        with pytest.raises(ValidationError):
            prova(**campi)
    assert prova().temporanea


@pytest.mark.django_db
def test_il_file_nuovo_sostituisce_chi_c_era(
    temporanea, segretaria, django_capture_on_commit_callbacks
):
    primo = temporanea.file.get()
    resta = temporanea.ragazzi.get(codice_socio="7000001").pk
    with django_capture_on_commit_callbacks(execute=True):
        nuovo = temporanee.carica(temporanea, xlsx(riga(1), riga(9)), utente=segretaria)
        assert temporanea.ragazzi.count() == 3  # finché non si conferma
        assert temporanee.conferma(nuovo, utente=segretaria) == 2
    assert set(temporanea.ragazzi.values_list("codice_socio", flat=True)) == {"7000001", "7000009"}
    assert temporanea.ragazzi.get(codice_socio="7000001").pk == resta
    assert not archivio().exists(primo.file.name) and archivio().exists(nuovo.file.name)
    with pytest.raises(ValidationError):
        temporanee.conferma(nuovo, utente=segretaria)


@pytest.mark.django_db
def test_solo_la_segreteria_carica(temporanea, crea_utente):
    redazione = crea_utente("REDAZIONE_NEWSLETTER")
    with pytest.raises(PermissionDenied):
        temporanee.carica(temporanea, xlsx(riga(1)), utente=redazione)
    with pytest.raises(PermissionDenied):
        temporanee.sposta_chiusura(temporanea, datetime.date(2099, 1, 1), utente=redazione)


@pytest.mark.django_db
def test_file_abbandonati_e_orfani(temporanea, segretaria, django_capture_on_commit_callbacks):
    caricato = temporanee.carica(temporanea, xlsx(riga(5)), utente=segretaria)
    orfano = archivio().save("mailing_list/orfano.xlsx", ContentFile(b"x"))
    temporanee.scarta_file_vecchi()
    assert archivio().exists(orfano) and temporanea.file.count() == 2
    ieri = timezone.now() - datetime.timedelta(days=2)
    FileRagazzi.objects.filter(pk=caricato.pk).update(caricato_il=ieri)
    with django_capture_on_commit_callbacks(execute=True):
        temporanee.scarta_file_vecchi()
    assert temporanea.file.count() == 1 and not archivio().exists(caricato.file.name)


@pytest.mark.django_db
def test_gli_orfani_spariscono_dopo_un_ora(temporanea, monkeypatch):
    orfano = archivio().save("mailing_list/orfano.xlsx", ContentFile(b"x"))
    monkeypatch.setattr(temporanee, "ATTESA_ORFANI", datetime.timedelta(0))
    temporanee.elimina_file_orfani()
    assert not archivio().exists(orfano)
    assert archivio().exists(temporanea.file.get().file.name)


@pytest.mark.django_db
def test_la_chiusura_si_sposta_solo_in_avanti(temporanea, segretaria):
    prima = temporanea.data_chiusura
    for sbagliata in (prima, prima - datetime.timedelta(days=1)):
        with pytest.raises(ValidationError):
            temporanee.sposta_chiusura(temporanea, sbagliata, utente=segretaria)
    nuova = prima + datetime.timedelta(days=30)
    temporanee.sposta_chiusura(temporanea, nuova, utente=segretaria)
    temporanea.refresh_from_db()
    assert temporanea.data_chiusura == nuova
    assert Storico.objects.filter(azione="mailing_list.chiusura_spostata").exists()


@pytest.mark.django_db
def test_avviso_alla_scadenza_una_volta(temporanea, segretaria, monkeypatch):
    avvisi = []
    monkeypatch.setattr(
        aggiornamento, "avvisa", lambda utenti, avviso: avvisi.append((utenti, avviso))
    )
    temporanee.avvisa_scadenze()
    assert avvisi == []
    scade(temporanea, 0)
    temporanee.avvisa_scadenze()
    temporanee.avvisa_scadenze()
    ((utenti, avviso),) = avvisi
    assert utenti == [segretaria] and "@" not in avviso.titolo + avviso.testo
    temporanea.refresh_from_db()
    temporanee.sposta_chiusura(
        temporanea, timezone.localdate() + datetime.timedelta(days=1), utente=segretaria
    )
    temporanea.refresh_from_db()
    assert temporanea.scadenza_avvisata_il is None


# --- Distruzione -------------------------------------------------------------------------------


@pytest.mark.django_db
def test_a_google_va_solo_l_email(temporanea, google, accendi):
    accendi(temporanea)
    assert {f"eg{n}@example.com" for n in range(3)} <= set(google.membri_di(INDIRIZZO))
    assert "Guida" not in repr(google.diario) and "Volpi" not in repr(google.diario)


@pytest.mark.django_db
def test_distruzione_completa(temporanea, google, accendi, segretaria):
    accendi(temporanea)
    services.escludi(temporanea, "ragazzo", temporanea.ragazzi.all()[0].pk, utente=segretaria)
    nome_file = temporanea.file.get().file.name
    chiusura = timezone.localdate() - datetime.timedelta(days=20)
    MailingList.objects.update(data_chiusura=chiusura)
    temporanee.distruggi_scadute()
    assert MailingList.objects.exists() and google.elenco  # non è ancora passato un mese
    scade(temporanea)
    temporanee.distruggi_scadute()
    assert not google.elenco and not archivio().exists(nome_file)
    for modello_dati in (MailingList, RagazzoInLista, FileRagazzi, Iscritto, Escluso):
        assert not modello_dati.objects.exists()
    registro = ListaDistrutta.objects.get()
    assert (registro.nome, registro.evento, registro.membri) == (
        "Campetti",
        "Campetti di prova",
        3,
    )
    resto = repr([*Storico.objects.values(), *ListaDistrutta.objects.values()])
    for vietato in ("eg0@", "eg1@", "Guida1", "7000001", "Volpi"):
        assert vietato not in resto


@pytest.mark.django_db
def test_se_google_non_risponde_non_risulta_distrutta(
    temporanea, google, accendi, segretaria, monkeypatch, caplog
):
    accendi(temporanea)
    avvisi = []
    monkeypatch.setattr(aggiornamento, "avvisa", lambda utenti, avviso: avvisi.append(avviso))
    scade(temporanea)
    google.guasti["elimina"] = ErroreGoogle("Google non risponde.")
    temporanee.distruggi_scadute()
    temporanea.refresh_from_db()
    assert temporanea.in_distruzione_dal and not temporanea.accesa
    assert temporanea.ragazzi.count() == 3 and archivio().exists(temporanea.file.get().file.name)
    assert not ListaDistrutta.objects.exists()
    assert not Storico.objects.filter(azione="mailing_list.distrutta").exists()
    assert "@" not in caplog.text
    # Non si riaccende, non si sposta, non si carica più
    with pytest.raises(ValidationError):
        services.anteprima(temporanea, utente=segretaria)
    with pytest.raises(ValidationError):
        temporanee.carica(temporanea, xlsx(riga(1)), utente=segretaria)
    # Si riprova dopo mezz'ora, e non prima
    google.guasti.clear()
    temporanee.distruggi_scadute()
    assert MailingList.objects.exists()
    MailingList.objects.update(riprova_dal=timezone.now())
    temporanee.distruggi_scadute()
    assert not MailingList.objects.exists() and not google.elenco
    assert len(avvisi) == 1


@pytest.mark.django_db
def test_senza_collegamento_non_si_dichiara_distrutta(temporanea, google, accendi, settings):
    accendi(temporanea)
    scade(temporanea)
    settings.GRUPPI_SERVICE_ACCOUNT_JSON = ""
    temporanee.distruggi_scadute()
    assert MailingList.objects.exists() and google.elenco


@pytest.mark.django_db
def test_gruppo_gia_eliminato_a_mano(temporanea, google, accendi):
    accendi(temporanea)
    google.sparisce(temporanea.gruppo_id)
    scade(temporanea)
    temporanee.distruggi_scadute()
    assert ListaDistrutta.objects.exists()


@pytest.mark.django_db
def test_mai_accesa_si_distrugge_senza_google(temporanea, google):
    google.nasce(INDIRIZZO)  # un gruppo di altri, con lo stesso indirizzo
    scade(temporanea)
    temporanee.distruggi_scadute()
    assert ListaDistrutta.objects.exists() and google.elenco and google.diario == []


@pytest.mark.django_db
def test_una_lista_accesa_non_si_rimuove_a_mano(temporanea, google, accendi, segretaria):
    accendi(temporanea)
    services.spegni(temporanea, utente=segretaria)
    with pytest.raises(ValidationError, match="si distrugge da sola"):
        services.rimuovi(temporanea, utente=segretaria)


def test_l_unione_di_due_eventi_sposta_la_lista(temporanea, segretaria):
    lista = temporanea
    doppione, giusto = lista.evento, Evento.objects.create(titolo="Quello giusto")
    Evento.objects.filter(pk=doppione.pk).update(convalidato=False)
    eventi.unisci(doppione, giusto, utente=segretaria)
    lista.refresh_from_db()
    assert lista.evento == giusto
