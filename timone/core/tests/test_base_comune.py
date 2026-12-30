"""La base comune usata da tutti i moduli."""

import datetime
from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.test import RequestFactory

from timone.accounts import permessi
from timone.accounts.inviti import EmailGiaUsata, assicura_accesso
from timone.accounts.models import Ruolo, User
from timone.core import anno, cifratura, denaro, menu, notifiche, storico


@pytest.mark.parametrize(
    ("giorno", "atteso"), [((2026, 9, 30), 2026), ((2026, 10, 1), 2027), ((2027, 1, 1), 2027)]
)
def test_anno_scout(giorno, atteso):
    assert anno.anno_scout(datetime.date(*giorno)) == atteso
    assert anno.inizio(atteso) <= datetime.date(*giorno) <= anno.fine(atteso)
    assert anno.etichetta(2027) == "2026/27"


def test_importi():
    assert denaro.in_euro(123456) == "1.234,56 €"
    assert denaro.in_euro(-5) == "-0,05 €"
    assert [denaro.da_testo(t) for t in ("1.234,5", "12", "0,05", "-3,10 €")] == [
        123450,
        1200,
        5,
        -310,
    ]
    assert (denaro.arrotonda(Decimal("0.5")), denaro.arrotonda(Decimal("2.5"))) == (1, 3)
    for sbagliato in ("12.50", "1,234", "abc", "", "1e3"):
        with pytest.raises(ValueError):
            denaro.da_testo(sbagliato)


def test_cifratura(settings):
    settings.TIMONE_CHIAVE_CIFRATURA = "una"
    cifrato = cifratura.cifra("IT00X")
    assert "IT00X" not in cifrato and cifratura.decifra(cifrato) == "IT00X"
    settings.TIMONE_CHIAVE_CIFRATURA = "altra"
    with pytest.raises(cifratura.ValoreIllegibile):
        cifratura.decifra(cifrato)


def test_permessi_dai_ruoli_attivi(crea_utente, db):
    segretaria, semplice = crea_utente("SEGRETERIA"), crea_utente()
    assert permessi.e_segreteria(segretaria) and not permessi.e_amministratore(segretaria)
    assert permessi.e_capo(semplice) and not permessi.e_segreteria(semplice)
    ieri = datetime.date.today() - datetime.timedelta(days=1)
    segretaria.ruoli.update(dal=ieri, al=ieri)
    assert not permessi.e_segreteria(User.objects.get(pk=segretaria.pk))
    assert permessi.e_amministratore(User.objects.create_superuser("e@example.org", "x"))


def test_i_ruoli_globali_vengono_solo_da_sestante(crea_utente):
    with pytest.raises(IntegrityError), transaction.atomic():
        Ruolo.objects.create(utente=crea_utente(), tipo="ADMIN", origine="SEGRETERIA")


def test_view_con_regola(crea_utente):
    view = permessi.richiede(permessi.e_segreteria)(lambda r: "ok")
    richiesta = RequestFactory().get("/")
    richiesta.user = crea_utente("SEGRETERIA")
    assert view(richiesta) == "ok"
    richiesta.user = crea_utente()
    with pytest.raises(PermissionDenied):
        view(richiesta)


def test_menu_secondo_i_permessi(crea_utente, monkeypatch):
    monkeypatch.setattr(menu, "_SEZIONI", {})
    menu.registra_sezione(menu.Sezione("Prova", "home", permessi.e_segreteria, 1))
    richiesta = RequestFactory().get("/")
    richiesta.user = crea_utente()
    assert menu.menu(richiesta)["menu_sezioni"] == []
    richiesta.user = crea_utente("SEGRETERIA")
    assert [s.etichetta for s, _ in menu.menu(richiesta)["menu_sezioni"]] == ["Prova"]


def test_un_avviso_fallito_non_blocca(crea_utente, monkeypatch, django_capture_on_commit_callbacks):
    arrivati = []

    def rotto(utente, avviso):
        raise RuntimeError

    monkeypatch.setattr(notifiche, "CANALI", [rotto, lambda u, a: arrivati.append(u.pk)])
    utente = crea_utente()
    with django_capture_on_commit_callbacks(execute=True):
        notifiche.avvisa([utente, utente, None], notifiche.Avviso("t", "x"))
        assert arrivati == []
    assert arrivati == [utente.pk]


def test_storico(crea_utente):
    utente = crea_utente()
    storico.registra("prova", utente, utente=utente, numero=3)
    voce = storico.di(utente).get()
    assert (voce.azione, voce.utente, voce.dettagli) == ("prova", utente, {"numero": 3})


def test_assicura_accesso(crea_capo, crea_utente):
    capo, segretaria = crea_capo(), crea_utente("SEGRETERIA")
    primo = assicura_accesso(capo, "Nuovo@Example.org", richiesto_da=segretaria)
    assert (primo.nuovo, primo.utente.email, primo.utente.capo) == (True, "nuovo@example.org", capo)
    assert not assicura_accesso(capo, "altra@example.org", richiesto_da=segretaria).nuovo
    with pytest.raises(EmailGiaUsata):
        assicura_accesso(crea_capo(), "nuovo@example.org", richiesto_da=segretaria)


def test_ricerca_capi(crea_capo):
    from timone.anagrafica.models import Capo

    anna = crea_capo(nome="Anna", cognome="Verdi")
    crea_capo(nome="Anna", cognome="Neri", attivo=False)
    assert list(Capo.objects.attivi().cerca("verdi anna")) == [anna]
    assert list(Capo.objects.cerca(anna.codice_socio)) == [anna]
