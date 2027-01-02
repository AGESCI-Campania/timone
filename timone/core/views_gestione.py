"""Impostazioni della piattaforma, testi delle email, informativa e aggiornamenti."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.http import Http404, HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from timone.accounts.middleware import non_per_altri
from timone.accounts.permessi import e_amministratore, e_segreteria, e_tecnico, richiede
from timone.accounts.views import collegamento_sestante

from . import aggiornamenti as aggiorna
from . import da_sapere
from . import informativa as info
from . import testi as registro
from .conservazione import regole
from .forms import InformativaForm, TestoEmailForm
from .impostazioni import pannelli
from .models import (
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
    """Una sezione per argomento. Si invia una sezione alla volta: le altre non cambiano."""
    visibili = pannelli(request.user)
    aperta, sbagliato = request.GET.get("apri", ""), None
    if request.method == "POST":
        aperta = request.POST.get("sezione", "generale")
        scelto = next((p for p in visibili if p.codice == aperta), None)
        if scelto is None or scelto.modulo is None or scelto.salva is None:
            raise Http404
        form = scelto.modulo(request.POST)
        if form.is_valid():
            scelto.salva(form, request.user)
            messages.success(request, f"{scelto.titolo}: impostazioni salvate.")
            return redirect(f"{reverse('core:impostazioni')}?apri={aperta}#{aperta}")
        sbagliato = form
    sezioni = []
    for p in visibili:
        form_della_sezione = None
        if p.modulo:
            form_della_sezione = sbagliato if p.codice == aperta and sbagliato else p.modulo(None)
        sezioni.append(
            {
                "pannello": p,
                "stato": p.stato() if p.stato else None,
                "form": form_della_sezione,
                "apribile": not p.modulo and (p.apribile is None or p.apribile(request.user)),
                "extra": p.contesto() if p.contesto else {},
            }
        )
    return render(request, "core/impostazioni.html", {"sezioni": sezioni, "aperta": aperta})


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
@richiede(e_tecnico)
def aggiornamenti(request: HttpRequest) -> HttpResponse:
    recente = aggiorna.autenticazione_recente(request)
    if request.method == "POST":
        if getattr(request.user, "utente_reale", None):
            raise PermissionDenied
        azione = request.POST.get("azione")
        try:
            if azione == "controlla":
                aggiorna.controlla_release()
            elif azione in ("annulla", "aggiorna") and not recente:
                raise ValidationError("Prima conferma la tua identità.")
            elif azione == "annulla":
                aggiorna.annulla(request.user)
                messages.success(request, "Aggiornamento annullato.")
            elif azione == "aggiorna":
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
        # Il superutente di emergenza non passa da Sestante: esce e rientra
        "conferma": ""
        if request.user.is_superuser
        else collegamento_sestante(request, request.path),
        "ultima": ultima,
        "in_corso": ultima if ultima and ultima.aperta else None,
        "mostra_chi": e_amministratore(request.user),  # il ruolo tecnico non vede dati di persone
        "richieste": RichiestaAggiornamento.objects.select_related("richiesta_da")[:10],
    }
    return render(request, "core/aggiornamenti.html", contesto)


# --- Versione nuova e «Da sapere» (D-80) --------------------------------------------------


@require_safe
@never_cache
def versione(request: HttpRequest) -> JsonResponse:
    """Chiamata da versione.js. La versione si dice solo a chi ha fatto l'accesso."""
    if not request.user.is_authenticated:
        return JsonResponse({}, status=403)
    return JsonResponse({"versione": aggiorna.versione_in_uso()})


@require_POST
@login_required
@non_per_altri
def ho_capito(request: HttpRequest, codice: str) -> HttpResponse:
    da_sapere.segna_letto(request.user, codice)
    return redirect("home")
