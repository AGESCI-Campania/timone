"""Le azioni delle pagine della newsletter, con i permessi (D-47, D-51, D-53, D-55).

Qui non si scrive mai su OneSignal: lo fa lo scheduler. L'unica chiamata è la prova del collegamento.
"""

from collections import Counter
from collections.abc import Iterator
from typing import Any

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Count, QuerySet
from django.urls import reverse
from django.utils import timezone

from timone.accounts.permessi import e_amministratore, e_segreteria
from timone.core.cifratura import cifra
from timone.core.cose_da_fare import CosaDaFare
from timone.core.impostazioni import Stato
from timone.core.storico import registra
from timone.pubblici.models import Destinatari, Pubblico
from timone.pubblici.services import (
    descrizione,
    gestisce_pubblici,
    numero_previsto,
    numero_visibile,
)
from timone.pubblici.services import visibili as pubblici_visibili

from .client import ATTESE_BREVI
from .etichette import NOSTRE, corrisponde, filtri_di
from .iscritti import campo_di, candidati, impronta
from .models import Allineamento, AppOneSignal, Iscritto, Rimozione, Segmento
from .segmenti import POSTI, posti_occupati
from .sincronizzazione import collega

A = Allineamento.Stato

# --- Permessi ----------------------------------------------------------------------


def visibili(utente: Any) -> QuerySet[AppOneSignal]:
    """La redazione vede le app per pubblicare e per i numeri; il resto è della segreteria."""
    return AppOneSignal.objects.all() if gestisce_pubblici(utente) else AppOneSignal.objects.none()


def _richiedi(regola: Any, utente: Any) -> None:
    if not regola(utente):
        raise PermissionDenied


def _bloccata(app: AppOneSignal) -> AppOneSignal:
    return AppOneSignal.objects.select_for_update().get(pk=app.pk)


# --- App: solo l'amministratore ------------------------------------------------------


@transaction.atomic
def salva_app(app: AppOneSignal, *, chiave: str, utente: Any) -> AppOneSignal:
    """La chiave si scrive e basta: né le pagine né lo storico la mostrano."""
    _richiedi(e_amministratore, utente)
    nuova = app.pk is None
    if nuova and not chiave:
        raise ValidationError("Inserisci la chiave dell'app.")
    if not nuova:
        prima = _bloccata(app)
        fermi = prima.app_id != app.app_id or prima.destinatari != app.destinatari
        if fermi and (prima.allineata_il or prima.iscritti.exists() or prima.esclusi.exists()):
            raise ValidationError(
                "L'app è già in uso: identificativo e destinatari non si possono più cambiare."
            )
    if chiave:
        app.chiave_cifrata = cifra(chiave)
    if nuova:
        app.save()
    else:
        app.save(update_fields=["nome", "app_id", "destinatari", "chiave_cifrata"])
        AppOneSignal.objects.filter(pk=app.pk).update(riprova_dal=None)
    registra(
        "newsletter.app_creata" if nuova else "newsletter.app_modificata",
        app,
        utente=utente,
        nome=app.nome,
        destinatari=app.destinatari,
        chiave_cambiata=bool(chiave),
    )
    return app


def prova(app: AppOneSignal, *, utente: Any) -> None:
    """Solo lettura. Solleva `ErroreOneSignal` con il motivo."""
    _richiedi(e_amministratore, utente)
    collega(app, attese=ATTESE_BREVI).prova()


@transaction.atomic
def imposta_attiva(app: AppOneSignal, attiva: bool, *, utente: Any) -> None:
    _richiedi(e_amministratore, utente)
    AppOneSignal.objects.filter(pk=app.pk).update(attiva=attiva, riprova_dal=None)
    registra("newsletter.app_attiva" if attiva else "newsletter.app_sospesa", app, utente=utente)


# --- Aggiornamenti e allineamento: segreteria ----------------------------------------------


def aggiorna_adesso(app: AppOneSignal, *, utente: Any) -> None:
    _richiedi(e_segreteria, utente)
    if not app.pronta:
        raise ValidationError("L'app non è ancora pronta.")
    AppOneSignal.objects.filter(pk=app.pk).update(
        in_attesa_dal=timezone.now(), riprova_dal=None, controllata_il=None
    )


@transaction.atomic
def procedi(app: AppOneSignal, *, utente: Any) -> None:
    """L'aggiornamento si era fermato perché sparirebbero troppi iscritti."""
    _richiedi(e_segreteria, utente)
    app = _bloccata(app)
    if not app.da_confermare:
        raise ValidationError("Non c'è niente da confermare.")
    AppOneSignal.objects.filter(pk=app.pk).update(
        confermato=True, in_attesa_dal=timezone.now(), riprova_dal=None
    )
    registra("newsletter.uscite_confermate", app, utente=utente, motivo=app.problema)


def allineamento_aperto(app: AppOneSignal) -> Allineamento | None:
    return app.allineamenti.filter(stato__in=(A.RICHIESTO, A.PRONTO)).first()


@transaction.atomic
def chiedi_allineamento(app: AppOneSignal, *, utente: Any) -> Allineamento:
    _richiedi(e_segreteria, utente)
    app = _bloccata(app)
    if not app.attiva or not app.chiave_cifrata:
        raise ValidationError("L'app è sospesa o manca la chiave: se ne occupa l'amministratore.")
    if allineamento_aperto(app):
        raise ValidationError("C'è già un controllo in corso.")
    AppOneSignal.objects.filter(pk=app.pk).update(riprova_dal=None)
    registra("newsletter.allineamento_chiesto", app, utente=utente)
    return Allineamento.objects.create(app=app, richiesto_da=utente)


def _concludi(allineamento: Allineamento, stato: str) -> None:
    allineamento.stato = stato
    allineamento.righe = []
    allineamento.concluso_il = timezone.now()
    allineamento.save()


@transaction.atomic
def annulla_allineamento(app: AppOneSignal, *, utente: Any) -> None:
    _richiedi(e_segreteria, utente)
    app = _bloccata(app)
    aperto = allineamento_aperto(app)
    if aperto is not None:
        _concludi(aperto, A.ANNULLATO)
        registra("newsletter.allineamento_annullato", app, utente=utente)


@transaction.atomic
def conferma_allineamento(
    app: AppOneSignal, pk: int, *, etichette: list[str], sposta: bool, utente: Any
) -> None:
    """Vale solo per l'elenco visto. Da qui in poi Timone può scrivere su OneSignal."""
    _richiedi(e_segreteria, utente)
    app = _bloccata(app)
    pronto = app.allineamenti.select_for_update().filter(pk=pk, stato=A.PRONTO).first()
    if pronto is None:
        raise ValidationError("Il controllo non è più valido: ripetilo.")
    scelte = sorted(set(etichette) & pronto.etichette.keys() - set(NOSTRE))
    da_spostare = [r for r in pronto.righe if r["tipo"] == "spostare" and r["onesignal_id"]]
    altri = Destinatari.RS if app.destinatari == Destinatari.CAPI else Destinatari.CAPI
    if sposta:
        for riga in da_spostare:
            Rimozione.objects.get_or_create(
                app=app,
                alias=Rimozione.Alias.ONESIGNAL,
                valore=riga["onesignal_id"],
                defaults={"impronta": impronta(riga["email"]), "destinazione": altri},
            )
    _concludi(pronto, A.CONFERMATO)
    AppOneSignal.objects.filter(pk=app.pk).update(
        allineata_il=app.allineata_il or timezone.now(),
        etichette_vecchie=sorted({*app.etichette_vecchie, *scelte}),
        in_attesa_dal=timezone.now(),
        controllata_il=None,
        riprova_dal=None,
    )
    registra(
        "newsletter.allineamento_confermato",
        app,
        utente=utente,
        etichette=scelte,
        spostati=len(da_spostare) if sposta else 0,
        **pronto.riepilogo,
    )


# --- Indirizzi di più persone ---------------------------------------------------------------


def da_scegliere(app: AppOneSignal, *, utente: Any) -> list[dict[str, Any]]:
    """Gli indirizzi usati da più persone con dati diversi, con le persone fra cui scegliere."""
    _richiedi(e_segreteria, utente)
    iscritti = list(app.iscritti.filter(da_scegliere=True).order_by("email"))
    if not iscritti:
        return []
    per_email = candidati(app.destinatari)
    return [{"iscritto": i, "candidati": per_email.get(i.email, [])} for i in iscritti]


@transaction.atomic
def scegli(app: AppOneSignal, iscritto_pk: int, persona_pk: int, *, utente: Any) -> None:
    _richiedi(e_segreteria, utente)
    iscritto = app.iscritti.select_for_update().filter(pk=iscritto_pk, da_scegliere=True).first()
    possibili = candidati(app.destinatari).get(iscritto.email, []) if iscritto else []
    scelto = next((c for c in possibili if c.persona.pk == persona_pk), None)
    if iscritto is None or scelto is None:
        raise ValidationError("L'elenco è cambiato: controlla di nuovo.")
    iscritto.capo = iscritto.giovane = None
    setattr(iscritto, campo_di(scelto.persona), scelto.persona)
    iscritto.etichette = scelto.etichette
    iscritto.da_scegliere = False
    iscritto.scelta_il = timezone.now()
    # Mai lo stato: nel frattempo può essere arrivata una disiscrizione
    iscritto.save(update_fields=["capo", "giovane", "etichette", "da_scegliere", "scelta_il"])
    AppOneSignal.objects.filter(pk=app.pk).update(in_attesa_dal=timezone.now())
    registra("newsletter.persona_scelta", iscritto, utente=utente, persona=persona_pk)


# --- Segmenti: segreteria, amministratore e redazione ------------------------------------------


@transaction.atomic
def pubblica(pubblico: Pubblico, app: AppOneSignal, *, utente: Any) -> Segmento:
    _richiedi(gestisce_pubblici, utente)
    app = _bloccata(app)
    if not app.pronta:
        raise ValidationError("L'app non è ancora pronta: serve prima l'allineamento iniziale.")
    if pubblico.destinatari != app.destinatari:
        raise ValidationError(f"«{app.nome}» è solo per {app.get_destinatari_display()}.")
    filtri_di(pubblico)  # spiega subito se supera i limiti
    segmento = app.segmenti.select_for_update().filter(pubblico=pubblico).first()
    if segmento is not None and segmento.stato != Segmento.Stato.DA_RITIRARE:
        raise ValidationError("Il pubblico è già pubblicato in quest'app.")
    if segmento is None:
        if posti_occupati(app) >= POSTI:
            raise ValidationError(
                f"I {POSTI} posti di «{app.nome}» sono tutti occupati: ritira prima un segmento."
            )
        segmento = Segmento(app=app, pubblico=pubblico)
    segmento.stato = Segmento.Stato.DA_PUBBLICARE
    segmento.problema = ""
    segmento.pubblicato_da = utente
    segmento.save()
    registra("newsletter.segmento_pubblicato", segmento, utente=utente, nome=pubblico.nome)
    return segmento


@transaction.atomic
def ritira(segmento: Segmento, *, utente: Any) -> None:
    _richiedi(gestisce_pubblici, utente)
    segmento = Segmento.objects.select_for_update(of=("self",)).get(pk=segmento.pk)
    segmento.stato = Segmento.Stato.DA_RITIRARE
    segmento.problema = ""
    segmento.save()
    registra("newsletter.segmento_ritirato", segmento, utente=utente, nome=segmento.pubblico.nome)


def righe_segmenti(utente: Any) -> list[dict[str, Any]]:
    """Per ogni app i pubblici adatti: quanti dovrebbero essere e quanti il segmento raggiunge."""
    pubblici = list(pubblici_visibili(utente))
    righe = []
    for app in visibili(utente):
        presenti = list(
            app.iscritti.filter(stato=Iscritto.Stato.PRESENTE).values_list(
                "etichette_inviate", flat=True
            )
        )
        segmenti = {s.pubblico_id: s for s in app.segmenti.all()}
        voci = []
        for pubblico in pubblici:
            if pubblico.destinatari != app.destinatari:
                continue
            troppo, raggiunti = "", 0
            try:
                filtri = filtri_di(pubblico)
                raggiunti = sum(corrisponde(filtri, e) for e in presenti)
            except ValidationError as errore:
                troppo = " ".join(errore.messages)
            previsti = numero_previsto(pubblico)
            minori = pubblico.minori
            voci.append(
                {
                    "pubblico": pubblico,
                    "descrizione": descrizione(pubblico),
                    "segmento": segmenti.get(pubblico.pk),
                    "troppo": troppo,
                    "previsti": numero_visibile(utente, previsti, minori=minori),
                    "raggiunti": numero_visibile(utente, raggiunti, minori=minori),
                    "incarico": any("incarico" in b for b in pubblico.criteri.get("blocchi", [])),
                }
            )
        righe.append(
            {
                "app": app,
                "voci": voci,
                "occupati": posti_occupati(app),
                "posti": POSTI,
                "pieno": posti_occupati(app) >= POSTI,
            }
        )
    return righe


# --- Numeri ---------------------------------------------------------------------------------------


def numeri(app: AppOneSignal, utente: Any) -> list[tuple[str, str]]:
    per_stato: Counter[str] = Counter(
        dict(app.iscritti.order_by().values_list("stato").annotate(n=Count("pk")))
    )
    voci = [
        (stato.label, numero_visibile(utente, per_stato[stato], minori=app.minori))
        for stato in Iscritto.Stato
        if stato != Iscritto.Stato.DISISCRITTO
        and (per_stato[stato] or stato == Iscritto.Stato.PRESENTE)
    ]
    # Anche chi non è più in anagrafica: di loro resta solo l'impronta
    usciti = app.esclusi.values("impronta").distinct().count()
    return [*voci, ("Disiscritti", numero_visibile(utente, usciti, minori=app.minori))]


def stato_delle_app() -> Stato:
    """Per la sezione «Newsletter» di Impostazioni."""
    attive = list(AppOneSignal.objects.filter(attiva=True))
    if not attive:
        return Stato("Nessuna app collegata", "warning")
    if any(a.problema or (a.da_confermare and not a.confermato) for a in attive):
        return Stato("Da controllare", "warning")
    return Stato(f"{len(attive)} app collegat{'a' if len(attive) == 1 else 'e'}", "success")


def da_fare(utente: Any) -> Iterator[CosaDaFare]:
    if not e_segreteria(utente):
        return
    for app in AppOneSignal.objects.filter(attiva=True):
        pagina = reverse("newsletter:app", args=[app.pk])
        if app.allineamenti.filter(stato=A.PRONTO).exists():
            yield CosaDaFare(
                f"Newsletter «{app.nome}»: iscritti da controllare e confermare",
                reverse("newsletter:allineamento", args=[app.pk]),
            )
        if app.da_confermare and not app.confermato:
            yield CosaDaFare(f"Newsletter «{app.nome}»: aggiornamento fermo", pagina, urgente=True)
        elif app.problema:
            yield CosaDaFare(f"Newsletter «{app.nome}»: da controllare", pagina)
        if n := app.iscritti.filter(da_scegliere=True).count():
            yield CosaDaFare(
                f"Newsletter «{app.nome}»: indirizzi usati da più persone",
                reverse("newsletter:scelte", args=[app.pk]),
                n,
            )
