"""Impostazioni → Email e Impostazioni → Collegamenti: solo amministratori.

I segreti si ricevono e non si mostrano più, tranne quello generato qui, una volta sola.
"""

import logging
from collections.abc import Callable
from typing import Any

from django.contrib import messages
from django.db import transaction
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods, require_safe

from timone.accounts.middleware import non_per_altri
from timone.accounts.permessi import e_amministratore, richiede

from . import configurazione, limiti, mail, posta
from .collegamenti import COLLEGAMENTI
from .forms_configurazione import GoogleForm, ModuloConfigurazione, SmtpForm

log = logging.getLogger("timone.configurazione")

MODULI_EMAIL: dict[str, type[ModuloConfigurazione]] = {"google": GoogleForm, "smtp": SmtpForm}
PROVE_ALL_ORA = 5


def _riservata(view: Callable[..., HttpResponse]) -> Callable[..., Any]:
    """Regole comuni alle pagine che ricevono segreti."""
    protetta = richiede(e_amministratore)(non_per_altri(view))
    metodi = require_http_methods(["GET", "HEAD", "POST"])
    return sensitive_post_parameters()(never_cache(metodi(protetta)))


def _togli(request: HttpRequest, ammessi: list[str]) -> None:
    nome = request.POST.get("segreto", "")
    if nome not in ammessi:
        raise Http404
    if configurazione.togli_segreto(nome, utente=request.user):
        messages.success(request, "Tolto. Se serve ancora, inseriscine uno nuovo.")


def _prova(request: HttpRequest) -> None:
    utente: Any = request.user
    if not configurazione.posta_configurata():
        messages.error(request, "Prima configura l'invio delle email.")
    elif not limiti.consenti("prova-email", utente.pk, massimo=PROVE_ALL_ORA, secondi=3600):
        messages.error(request, "Hai già fatto molte prove: aspetta un'ora.")
    else:
        try:
            posta.invia_prova(utente.indirizzo_avvisi)
        except Exception as errore:
            log.warning("Email di prova non inviata: %s", type(errore).__name__)
            messages.error(request, f"L'email di prova non è partita. {mail.spiega(errore)}")
        else:
            if configurazione.mailpit_attivo():
                esito = "Email di prova mandata a Mailpit: aprilo per leggerla."
            else:
                esito = (
                    f"Email di prova mandata a {utente.indirizzo_avvisi}. Se non arriva guarda nella "
                    "posta indesiderata."
                )
            messages.success(request, esito)


@_riservata
def email(request: HttpRequest) -> HttpResponse:
    azione = request.POST.get("azione", "")
    if azione == "prova":
        _prova(request)
        return redirect("core:email")
    if azione == "spegni":
        configurazione.spegni_posta(utente=request.user)
        messages.success(request, "Invio spento: da adesso Timone non manda email.")
        return redirect("core:email")
    if azione == "mailpit":
        configurazione.usa_mailpit(utente=request.user)
        messages.success(request, "Da adesso le email non escono: vanno tutte a Mailpit.")
        return redirect("core:email")
    if azione == "togli":
        _togli(request, ["gmail_chiave", "smtp_password"])
        return redirect("core:email")
    sbagliato: dict[str, ModuloConfigurazione] = {}
    if azione in MODULI_EMAIL:
        with transaction.atomic():
            form = MODULI_EMAIL[azione](
                request.POST, request.FILES, instance=configurazione.bloccata(), prefix=azione
            )
            valido = form.is_valid()
            if valido:
                form.salva(request.user)
        if valido:
            messages.success(request, "Salvato. Adesso manda un'email di prova.")
            return redirect("core:email")
        sbagliato[azione] = form
    riga = configurazione.leggi()
    problema = ""
    try:
        configurazione.posta()
    except configurazione.PostaNonConfigurata as errore:
        problema = str(errore)
    contesto = {
        "moduli": {
            nome: sbagliato.get(nome) or modulo(instance=configurazione.leggi(), prefix=nome)
            for nome, modulo in MODULI_EMAIL.items()
        },
        "riga": riga,
        "problema": problema,
        "mailpit": riga.email_modo == configurazione.Modo.MAILPIT,
        "puo_leggere_mailpit": not getattr(request.user, "utente_reale", None),
        "in_chiaro": riga.email_modo == configurazione.Modo.SMTP
        and riga.smtp_sicurezza == configurazione.Sicurezza.NESSUNA,
        "chiave_inserita": configurazione.inserito(riga, "gmail_chiave"),
        "password_inserita": configurazione.inserito(riga, "smtp_password"),
    }
    return render(request, "core/email.html", contesto)


@require_safe
@richiede(e_amministratore)
@never_cache
def collegamenti(request: HttpRequest) -> HttpResponse:
    elenco = [(c, c.attivo()) for c in COLLEGAMENTI.values()]
    return render(request, "core/collegamenti.html", {"collegamenti": elenco})


@_riservata
def collegamento(request: HttpRequest, codice: str) -> HttpResponse:
    voce = COLLEGAMENTI.get(codice)
    if voce is None:
        raise Http404
    segreti = voce.modulo(instance=configurazione.leggi()).segreti
    azione, generato, form = request.POST.get("azione", ""), "", None
    if azione == "togli":
        _togli(request, segreti)
        return redirect("core:collegamento", codice)
    if azione == "genera":
        if "onesignal_segreto" not in segreti:
            raise Http404
        # Mostrato in questa risposta e basta: né in sessione né nei messaggi
        generato = configurazione.genera_segreto_onesignal(utente=request.user)
    elif request.method == "POST":
        with transaction.atomic():
            form = voce.modulo(request.POST, request.FILES, instance=configurazione.bloccata())
            valido = form.is_valid()
            if valido:
                form.salva(request.user)
        if valido:
            messages.success(request, "Salvato.")
            return redirect("core:collegamento", codice)
    riga = configurazione.leggi()
    contesto = {
        "voce": voce,
        "attivo": voce.attivo(),
        "form": form or voce.modulo(instance=configurazione.leggi()),
        "inseriti": [nome for nome in segreti if configurazione.inserito(riga, nome)],
        "generabile": "onesignal_segreto" in segreti,
        "generato": generato,
    }
    return render(request, "core/collegamento.html", contesto)
