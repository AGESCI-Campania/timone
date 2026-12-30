"""Eliminazione dopo dieci anni di note, anticipi, giustificativi e IBAN (A-08)."""

import datetime

import pytest
from django.utils import timezone

from timone.anagrafica.anonimizzazione import anonimizza, elimina_esterni_scaduti, scaduti
from timone.anagrafica.models import BeneficiarioEsterno, Censimento
from timone.core import storico
from timone.core.anno import anno_scout
from timone.core.models import Storico
from timone.note_spese import anticipi, compilazione, conservazione, transizioni
from timone.note_spese.interfacce import piattaforma
from timone.note_spese.models import (
    Allegato,
    Anticipo,
    CopiaDrive,
    NotaSpese,
    ProfiloPagamento,
    RigaSpesa,
)

from .conftest import IBAN

SCADUTO = anno_scout() - 11
ULTIMO_DA_TENERE = anno_scout() - 10


@pytest.fixture
def iro(nomina):
    return nomina("IRO", "F")


def _invecchia(nota, anno):
    NotaSpese.objects.filter(pk=nota.pk).update(anno_spesa=anno)
    if nota.anno_pagamento:
        NotaSpese.objects.filter(pk=nota.pk).update(anno_pagamento=anno)


def test_la_nota_scaduta_sparisce_con_i_file(
    crea_nota, capo, porta, iro, django_capture_on_commit_callbacks
):
    vecchia = porta(crea_nota(capo), capo, "LIQUIDATA", iro)
    da_tenere = porta(crea_nota(capo), capo, "LIQUIDATA", iro)
    _invecchia(vecchia, SCADUTO)
    _invecchia(da_tenere, ULTIMO_DA_TENERE)
    allegato = vecchia.allegati.get()
    archivio, nome = allegato.file.storage, allegato.file.name
    assert archivio.exists(nome) and storico.di(vecchia).exists()
    voci = storico.di(vecchia)
    with django_capture_on_commit_callbacks(execute=True):
        assert conservazione.elimina_documenti_scaduti() == 1
    assert list(NotaSpese.objects.all()) == [da_tenere]
    assert not archivio.exists(nome) and Allegato.objects.count() == 1
    assert RigaSpesa.objects.count() == 1
    assert not voci.exists() and storico.di(da_tenere).exists()
    assert conservazione.elimina_documenti_scaduti() == 0


def test_la_copia_su_drive_si_cancella(crea_nota, capo, porta, iro, settings):
    settings.DRIVE_CONDIVISO_ID, settings.DRIVE_SERVICE_ACCOUNT_JSON = "x", "{}"
    nota = porta(crea_nota(capo), capo, "LIQUIDATA", iro)
    CopiaDrive.objects.filter(nota=nota).update(cartella="abc", stato="FATTA")
    _invecchia(nota, SCADUTO)
    conservazione.elimina_documenti_scaduti()
    copia = CopiaDrive.objects.get()
    assert copia.nota is None and copia.cartella == "abc" and copia.stato == "DA_CANCELLARE"


def test_conta_anche_l_anno_del_pagamento(crea_nota, capo, porta, iro):
    nota = porta(crea_nota(capo), capo, "LIQUIDATA", iro)
    NotaSpese.objects.update(anno_spesa=SCADUTO, anno_pagamento=ULTIMO_DA_TENERE)
    assert conservazione.elimina_documenti_scaduti() == 0
    assert NotaSpese.objects.get() == nota


def test_nota_e_anticipo_scadono_insieme(crea_nota, crea_anticipo, capo, porta, iro, segreteria):
    crea_anticipo(capo, "EROGATO", firma=iro, importo=100_00)
    nota = porta(crea_nota(capo), capo, "LIQUIDATA", iro)
    _invecchia(nota, SCADUTO)
    anticipo = Anticipo.objects.get()
    Anticipo.objects.update(ultimo_anno=SCADUTO)
    assert conservazione.elimina_documenti_scaduti() == 0  # deve ancora restituire
    anticipi.registra_restituzione(
        anticipo, segreteria, data=timezone.localdate(), riferimento="CRO"
    )
    assert conservazione.elimina_documenti_scaduti() == 0  # restituito quest'anno
    Anticipo.objects.update(ultimo_anno=SCADUTO)
    assert conservazione.elimina_documenti_scaduti() == 1
    assert not NotaSpese.objects.exists() and not Anticipo.objects.exists()


def test_anticipo_senza_nota(crea_anticipo, capo, segreteria):
    vecchio, nuovo = crea_anticipo(capo, "IN_VERIFICA"), crea_anticipo(capo)
    anticipi.respingi(vecchio, segreteria, "x")
    Anticipo.objects.filter(pk=vecchio.pk).update(ultimo_anno=SCADUTO)
    assert conservazione.elimina_documenti_scaduti() == 1
    assert Anticipo.objects.get() == nuovo


def test_bozze_vecchie(crea_nota, capo):
    vecchia, nuova = crea_nota(capo), crea_nota(capo)
    NotaSpese.objects.filter(pk=vecchia.pk).update(
        creata_il=timezone.now() - datetime.timedelta(days=366 * 11)
    )
    assert conservazione.elimina_documenti_scaduti() == 1
    assert NotaSpese.objects.get() == nuova


def _non_piu_censito(capo):
    capo.attivo = False
    capo.save()
    Censimento.objects.filter(codice__capo=capo).update(anno_scout=anno_scout() - 3)
    assert capo in scaduti()


def test_iban_del_profilo_anche_se_un_documento_trattiene_il_capo(
    crea_nota, capo, crea_utente, porta, iro
):
    altro = crea_utente()
    for utente in (capo, altro):
        compilazione.salva_profilo(utente, IBAN, "Prova", di={"capo_id": utente.capo_id})
    nota = porta(crea_nota(capo), capo, "LIQUIDATA", iro)
    _non_piu_censito(capo.capo)
    assert not anonimizza(capo.capo)
    assert conservazione.elimina_iban_scaduti() == 1
    assert ProfiloPagamento.objects.get().capo == altro.capo
    assert NotaSpese.objects.get(pk=nota.pk).iban_cifrato


def test_capo_anonimo_senza_bozze(crea_nota, capo, crea_utente):
    crea_nota(capo)
    altra = crea_nota(crea_utente())
    _non_piu_censito(capo.capo)
    assert anonimizza(capo.capo)
    assert NotaSpese.objects.get() == altra


def test_persona_non_socia(evento, centro, segreteria):
    def crea(nome):
        return piattaforma().crea_esterno({"nome": nome, "cognome": "Prova"}, segreteria)

    con_nota, senza, recente = crea("A"), crea("B"), crea("C")
    nota = compilazione.crea_nota(
        segreteria, evento=evento, incarico="Relatore", centro=centro, persona=con_nota
    )
    compilazione.imposta_iban(nota, segreteria, IBAN, "Prova A", anche_profilo=True)
    pk = {p.chiave: int(p.chiave.partition("-")[2]) for p in (con_nota, senza, recente)}
    tre_anni_fa = timezone.now() - datetime.timedelta(days=1100)
    Storico.objects.exclude(id_oggetto=str(pk[recente.chiave])).update(quando=tre_anni_fa)
    assert elimina_esterni_scaduti() == 1
    assert set(BeneficiarioEsterno.objects.values_list("nome", flat=True)) == {"A", "C"}
    assert conservazione.elimina_iban_scaduti() == 0
    NotaSpese.objects.update(creata_il=tre_anni_fa)
    ProfiloPagamento.objects.update(aggiornato_il=tre_anni_fa)
    assert conservazione.elimina_iban_scaduti() == 1


def test_una_nota_in_corso_recente_resta(crea_nota, capo):
    nota = transizioni.invia(crea_nota(capo), capo, dichiarazione=True)
    assert conservazione.elimina_documenti_scaduti() == 0
    assert NotaSpese.objects.get() == nota
