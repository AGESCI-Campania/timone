"""Soci con due codici: collegamento, blocchi, annullamento (D-68)."""

import datetime

import pytest

from timone.anagrafica import doppioni, incarichi
from timone.anagrafica.models import CodiceSocio, Incarico, PossibileDoppione, TipoIncarico
from timone.core import storico
from timone.core.anno import anno_scout

ANNO = anno_scout()
OGGI = datetime.date.today()


@pytest.fixture
def segretaria(crea_utente):
    return crea_utente("SEGRETERIA")


@pytest.fixture
def coppia(crea_capo):
    """La stessa persona con un codice vecchio e uno nuovo."""
    dati = {"nome": "Anna", "cognome": "Verdi", "data_nascita": datetime.date(1980, 3, 5)}
    vecchio = crea_capo(anno=ANNO - 1, attivo=False, **dati)
    nuovo = crea_capo(anno=ANNO, **dati)
    assert doppioni.cerca_doppioni() == 1
    return vecchio, nuovo, PossibileDoppione.objects.get()


def aggiorna(*capi):
    for capo in capi:
        capo.refresh_from_db()


@pytest.fixture
def tipo(db):
    return TipoIncarico.objects.create(codice="t", nome="T", posti="LIBERO")


def test_ricerca(crea_capo):
    nato = datetime.date(1980, 3, 5)
    crea_capo(nome="Anna", cognome="Verdì", data_nascita=nato)
    crea_capo(nome="ANNA", cognome="Verdi", data_nascita=nato)
    crea_capo(nome="Anna", cognome="Verdi", data_nascita=datetime.date(1980, 3, 6))
    crea_capo(nome="Anna", cognome="Verdi")  # senza data di nascita non basta il nome
    crea_capo(codice_fiscale="AAAAAA80C45F839X")
    crea_capo(codice_fiscale="AAAAAA80C45F839X")
    assert doppioni.cerca_doppioni() == 2
    assert [d.stesso_codice_fiscale for d in doppioni.da_controllare()] == [True, False]
    assert doppioni.cerca_doppioni() == 0


def test_vale_il_codice_piu_recente_e_tutto_segue_la_persona(
    coppia, segretaria, crea_utente, tipo, monkeypatch
):
    vecchio, nuovo, doppione = coppia
    account = crea_utente(capo=vecchio)
    incarico = Incarico.objects.create(capo=vecchio, tipo=tipo, dal=OGGI)
    chiamati = []
    monkeypatch.setattr(incarichi, "DOPO_INCARICO", [lambda c: chiamati.append(c.pk)])
    resta = doppioni.collega(doppione.pk, segretaria)
    assert resta == nuovo
    aggiorna(vecchio, nuovo, account, incarico)
    assert account.capo == nuovo and incarico.capo == nuovo
    assert nuovo.codici.count() == 2 and nuovo.attivo
    assert vecchio.unito_a == nuovo and not vecchio.attivo and vecchio.codice_valido is None
    assert set(chiamati) == {vecchio.pk, nuovo.pk}
    assert not doppioni.da_controllare().exists()
    voce = storico.di(nuovo).get(azione="capo.collegato")
    assert voce.dettagli["relazioni"]["anagrafica.incarico.capo"] == [incarico.pk]
    assert voce.dettagli["relazioni"]["accounts.user.capo"] == [account.pk]
    # Nello storico nessun dato personale, nemmeno il codice socio
    assert nuovo.codice_socio not in f"{voce.descrizione} {voce.dettagli}"


def test_stesso_anno_sceglie_la_segreteria(crea_capo, segretaria):
    uno, due = (crea_capo(codice_fiscale="AAAAAA80C45F839X") for _ in range(2))
    doppioni.cerca_doppioni()
    doppione = PossibileDoppione.objects.get()
    with pytest.raises(doppioni.SceltaNecessaria):
        doppioni.collega(doppione.pk, segretaria)
    with pytest.raises(doppioni.SceltaNecessaria):
        doppioni.collega(doppione.pk, segretaria, vale=0)
    valido = due.codice_valido_id
    assert doppioni.collega(doppione.pk, segretaria, vale=valido) == due
    aggiorna(uno, due)
    assert due.codice_valido_id == valido and uno.unito_a == due


def test_due_account_bloccano(coppia, segretaria, crea_utente):
    vecchio, nuovo, doppione = coppia
    primo, _ = crea_utente(capo=vecchio), crea_utente(capo=nuovo)
    with pytest.raises(doppioni.CollegamentoNonPossibile, match=primo.email):
        doppioni.collega(doppione.pk, segretaria)
    aggiorna(vecchio, doppione)
    assert vecchio.codici.count() == 1 and doppione.esito == "APERTO"


def test_stesso_incarico_nello_stesso_periodo_blocca(coppia, segretaria, tipo):
    vecchio, nuovo, doppione = coppia
    for capo in (vecchio, nuovo):
        Incarico.objects.create(capo=capo, tipo=tipo, dal=OGGI)
    with pytest.raises(doppioni.CollegamentoNonPossibile, match="stesso incarico"):
        doppioni.collega(doppione.pk, segretaria)
    aggiorna(vecchio)
    assert vecchio.incarichi.count() == 1 and vecchio.codice_valido is not None


def test_annullamento(coppia, segretaria, crea_utente, tipo):
    vecchio, nuovo, doppione = coppia
    account = crea_utente(capo=vecchio)
    prima = Incarico.objects.create(capo=vecchio, tipo=tipo, dal=OGGI, al=OGGI)
    codici = (vecchio.codice_socio, nuovo.codice_socio)
    doppioni.collega(doppione.pk, segretaria)
    domani = OGGI + datetime.timedelta(days=1)
    dopo = Incarico.objects.create(capo=nuovo, tipo=tipo, dal=domani)
    doppioni.annulla_collegamento(doppione.pk, segretaria)
    vecchio, nuovo = type(vecchio).objects.get(pk=vecchio.pk), type(nuovo).objects.get(pk=nuovo.pk)
    aggiorna(account, prima, dopo, doppione)
    assert (vecchio.codice_socio, nuovo.codice_socio) == codici
    assert (vecchio.attivo, nuovo.attivo, vecchio.unito_a) == (False, True, None)
    assert account.capo == vecchio and prima.capo == vecchio and dopo.capo == nuovo
    assert doppione.esito == "APERTO"
    with pytest.raises(doppioni.CollegamentoNonPossibile):
        doppioni.annulla_collegamento(doppione.pk, segretaria)


def test_annullamento_dopo_il_cambio_di_codice_valido(coppia, segretaria):
    """Se intanto l'import ha reso valido il codice dell'altra persona, torna ognuno al suo."""
    vecchio, nuovo, doppione = coppia
    codici = (vecchio.codice_socio, nuovo.codice_socio)
    doppioni.collega(doppione.pk, segretaria)
    aggiorna(nuovo)
    nuovo.codice_valido = CodiceSocio.objects.get(codice=codici[0])
    nuovo.save()
    doppioni.annulla_collegamento(doppione.pk, segretaria)
    vecchio, nuovo = type(vecchio).objects.get(pk=vecchio.pk), type(nuovo).objects.get(pk=nuovo.pk)
    assert (vecchio.codice_socio, nuovo.codice_socio) == codici


def test_collegamenti_in_catena(coppia, segretaria, crea_capo):
    vecchio, nuovo, primo = coppia
    terzo = crea_capo(anno=ANNO + 1)
    doppioni.collega(primo.pk, segretaria)
    aggiorna(nuovo)
    secondo = doppioni.segnala_a_mano(nuovo, terzo.codice_socio)
    doppioni.collega(secondo.pk, segretaria)
    aggiorna(vecchio)
    assert terzo.codici.count() == 3 and vecchio.unito_a == terzo
    with pytest.raises(doppioni.CollegamentoNonPossibile, match="annulla prima"):
        doppioni.annulla_collegamento(primo.pk, segretaria)
    doppioni.annulla_collegamento(secondo.pk, segretaria)
    doppioni.annulla_collegamento(primo.pk, segretaria)
    assert [c.codici.count() for c in (vecchio, nuovo, terzo)] == [1, 1, 1]


def test_persone_diverse_non_si_ripropongono(coppia, segretaria):
    _, _, doppione = coppia
    doppioni.persone_diverse(doppione.pk, segretaria)
    assert doppioni.cerca_doppioni() == 0 and not doppioni.da_controllare().exists()
    with pytest.raises(doppioni.CollegamentoNonPossibile, match="già stata presa"):
        doppioni.collega(doppione.pk, segretaria)


def test_segnalazione_a_mano(crea_capo, coppia, segretaria):
    vecchio, nuovo, doppione = coppia
    with pytest.raises(doppioni.CollegamentoNonPossibile, match="Nessun capo"):
        doppioni.segnala_a_mano(nuovo, "123")
    with pytest.raises(doppioni.CollegamentoNonPossibile, match="già della stessa"):
        doppioni.segnala_a_mano(nuovo, nuovo.codice_socio)
    doppioni.persone_diverse(doppione.pk, segretaria)
    assert doppioni.segnala_a_mano(nuovo, vecchio.codice_socio).esito == "APERTO"


@pytest.mark.parametrize("quale", [0, 1])
@pytest.mark.parametrize("caso", ["mia", "impersonando", "amministratore", "sospeso"])
def test_unire_e_separare_seguono_le_regole_dell_account(
    coppia, segretaria, crea_utente, caso, quale
):
    chi, doppione = segretaria, coppia[2]
    if caso in ("mia", "impersonando"):
        account = crea_utente("SEGRETERIA", capo=coppia[quale])
        if caso == "mia":
            chi = account
        else:
            chi.utente_reale = account
        attesa, chi_puo = "la tua", crea_utente("SEGRETERIA")
    else:
        account = crea_utente("ADMIN", capo=coppia[quale])
        if caso == "sospeso":
            type(account).objects.filter(pk=account.pk).update(gruppi_letti_il=None)
        attesa, chi_puo = "solo un amministratore", crea_utente("ADMIN")
    with pytest.raises(doppioni.CollegamentoNonPossibile, match=attesa):
        doppioni.collega(doppione.pk, chi)
    account.refresh_from_db()
    assert account.capo == coppia[quale]
    resta = doppioni.collega(doppione.pk, chi_puo)
    with pytest.raises(doppioni.CollegamentoNonPossibile, match=attesa):
        doppioni.annulla_collegamento(doppione.pk, chi)
    account.refresh_from_db()
    assert account.capo == resta
    doppioni.annulla_collegamento(doppione.pk, chi_puo)
