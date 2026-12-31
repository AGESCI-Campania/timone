"""Impostazioni della piattaforma, testi delle email, informativa e aggiornamenti."""

from django.conf import settings
from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods, require_safe

from timone.accounts.permessi import e_amministratore, e_segreteria, richiede

from . import aggiornamenti as aggiorna
from . import configurazione
from . import informativa as info
from . import testi as registro
from .canali import push_configurate
from .collegamenti import COLLEGAMENTI
from .conservazione import regole
from .forms import ImpostazioniForm, InformativaForm, TestoEmailForm
from .impostazioni import pannelli
from .models import (
    Impostazioni,
    RegistroConservazione,
    RichiestaAggiornamento,
    TestoEmail,
    VersioneInformativa,
)
from .storico import registra

leggi_e_invia = require_http_methods(["GET", "HEAD", "POST"])


@leggi_e_invia
@richiede(e_segreteria)
def impostazioni(request: HttpRequest) -> HttpResponse:
    form = ImpostazioniForm(request.POST or None, instance=Impostazioni.corrente())
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            riga = form.save()
            registra("impostazioni.modificate", riga, utente=request.user, campi=form.changed_data)
        messages.success(request, "Impostazioni salvate.")
        return redirect("core:impostazioni")
    stato = [
        ("Accesso con Sestante", bool(settings.SOCIALACCOUNT_PROVIDERS)),
        ("Invio delle email", configurazione.posta_configurata()),
        *((c.titolo, c.attivo()) for c in COLLEGAMENTI.values()),
        ("Notifiche push", push_configurate()),
        ("Aggiornamento dal web", aggiorna.installato()),
    ]
    contesto = {
        "form": form,
        "pannelli": pannelli(request.user),
        "stato": stato,
        "amministratore": e_amministratore(request.user),
    }
    return render(request, "core/impostazioni.html", contesto)


@require_safe
@richiede(e_segreteria)
def testi(request: HttpRequest) -> HttpResponse:
    cambiati = set(TestoEmail.objects.values_list("codice", flat=True))
    elenco = [(m, m.codice in cambiati) for m in registro.modelli()]
    return render(request, "core/testi.html", {"testi": elenco})


@leggi_e_invia
@richiede(e_segreteria)
def testo(request: HttpRequest, codice: str) -> HttpResponse:
    modello = registro.modello(codice)
    if modello is None:
        raise Http404
    riga = TestoEmail.objects.filter(codice=codice).first()
    if request.method == "POST" and request.POST.get("azione") == "originale":
        if riga:
            with transaction.atomic():
                registra("testo_email.originale", riga, utente=request.user, codice=codice)
                riga.delete()
        messages.success(request, "È tornato il testo originale.")
        return redirect("core:testo", codice)
    form = TestoEmailForm(
        request.POST or None,
        instance=riga or TestoEmail(codice=codice, oggetto=modello.oggetto, corpo=modello.corpo),
        modello=modello,
    )
    oggetto, corpo = registro.testo_attuale(modello)
    if request.method == "POST" and form.is_valid():
        oggetto, corpo = form.cleaned_data["oggetto"], form.cleaned_data["corpo"]
        if request.POST.get("azione") == "salva":
            with transaction.atomic():
                nuova = form.save(commit=False)
                nuova.aggiornato_da = request.user
                nuova.save()
                registra("testo_email.modificato", nuova, utente=request.user, codice=codice)
            messages.success(request, "Testo salvato.")
            return redirect("core:testo", codice)
    contesto = {
        "modello": modello,
        "form": form,
        "cambiato": riga is not None,
        "variabili": [(f"{{{k}}}", v) for k, v in modello.ammesse.items()],
        "anteprima": registro.componi(modello, oggetto, corpo, modello.esempi),
    }
    return render(request, "core/testo.html", contesto)


@require_safe
def informativa(request: HttpRequest) -> HttpResponse:
    """Pubblica. Senza una versione pubblicata mostra la bozza, segnalata come tale."""
    versione = info.pubblicata()
    bozza = versione is None
    versione = versione or info.bozza()
    contesto = {
        "versione": versione,
        "bozza": bozza,
        "html": info.in_html(versione.testo) if versione else "",
    }
    return render(request, "core/informativa.html", contesto)


@leggi_e_invia
@richiede(e_segreteria)
def informativa_modifica(request: HttpRequest) -> HttpResponse:
    bozza, pubblicata = info.bozza(), info.pubblicata()
    base = bozza or pubblicata
    azione = request.POST.get("azione", "")
    if azione == "pubblica":
        if not e_amministratore(request.user):
            raise PermissionDenied
        try:
            info.pubblica(request.user)
            messages.success(request, "Informativa pubblicata.")
        except ValidationError as errore:
            messages.error(request, " ".join(errore.messages))
        return redirect("core:informativa_modifica")
    form = InformativaForm(request.POST or None, initial={"testo": base.testo if base else ""})
    anteprima = None
    if request.method == "POST" and form.is_valid():
        if azione == "salva":
            info.salva_bozza(form.cleaned_data["testo"], request.user)
            messages.success(request, "Bozza salvata.")
            return redirect("core:informativa_modifica")
        anteprima = info.in_html(form.cleaned_data["testo"])
    contesto = {
        "form": form,
        "bozza": bozza,
        "pubblicata": pubblicata,
        "anteprima": anteprima,
        "puo_pubblicare": e_amministratore(request.user),
        "versioni": VersioneInformativa.objects.filter(pubblicata_il__isnull=False).select_related(
            "pubblicata_da"
        ),
    }
    return render(request, "core/informativa_modifica.html", contesto)


@require_safe
@richiede(e_segreteria)
def conservazione(request: HttpRequest) -> HttpResponse:
    contesto = {"regole": regole(), "registro": RegistroConservazione.objects.all()[:200]}
    return render(request, "core/conservazione.html", contesto)


@leggi_e_invia
@richiede(e_amministratore)
def aggiornamenti(request: HttpRequest) -> HttpResponse:
    recente = aggiorna.autenticazione_recente(request)
    if request.method == "POST":
        if getattr(request.user, "utente_reale", None):
            raise PermissionDenied
        azione = request.POST.get("azione")
        try:
            if azione == "controlla":
                aggiorna.controlla_release()
            elif azione == "annulla":
                aggiorna.annulla(request.user)
                messages.success(request, "Aggiornamento annullato.")
            elif azione == "aggiorna":
                if not recente:
                    raise ValidationError("Prima conferma la tua identità.")
                aggiorna.richiedi(request.user, request.POST.get("versione", ""))
                messages.success(request, "Aggiornamento richiesto.")
        except ValidationError as errore:
            messages.error(request, " ".join(errore.messages))
        return redirect("core:aggiornamenti")
    ultima = aggiorna.allinea()
    contesto = {
        "installata": aggiorna.versione_installata(),
        "release": aggiorna.ReleaseGitHub.corrente(),
        "disponibile": aggiorna.disponibile(),
        "installato": aggiorna.installato(),
        "recente": recente,
        "ultima": ultima,
        "in_corso": ultima if ultima and ultima.aperta else None,
        "richieste": RichiestaAggiornamento.objects.select_related("richiesta_da")[:10],
    }
    return render(request, "core/aggiornamenti.html", contesto)
