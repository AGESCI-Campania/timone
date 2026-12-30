"""Zone e gruppi: solo segreteria e amministratore."""

from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from timone.accounts.permessi import e_segreteria, richiede
from timone.core import storico

from . import services
from .forms import FormGruppo, FormNomeZona, FormUnione, FormZona
from .models import AliasZona, Gruppo, Zona


@richiede(e_segreteria)
def zone(request: HttpRequest) -> HttpResponse:
    form = FormNomeZona(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            nuova = services.crea_zona(form.cleaned_data["nome"], request.user)
        except services.StrutturaNonValida as errore:
            form.add_error("nome", str(errore))
        else:
            messages.success(request, f"Zona «{nuova}» creata.")
            return redirect("organizzazione:zona", nuova.pk)
    elenco = Zona.objects.annotate(
        n_gruppi=Count("gruppi", filter=Q(gruppi__attivo=True, gruppi__tipo=Gruppo.Tipo.GRUPPO))
    ).prefetch_related("alias")
    return render(request, "organizzazione/zone.html", {"zone": elenco, "form": form})


@richiede(e_segreteria)
def zona(request: HttpRequest, pk: int) -> HttpResponse:
    questa = get_object_or_404(Zona, pk=pk)
    form = FormZona(request.POST or None, instance=questa)
    if request.method == "POST" and form.is_valid():
        try:
            services.modifica_zona(
                questa, form.cleaned_data["nome"], form.cleaned_data["attiva"], request.user
            )
        except services.StrutturaNonValida as errore:
            form.add_error("nome", str(errore))
        else:
            messages.success(request, "Zona aggiornata.")
            return redirect("organizzazione:zona", pk)
    contesto = {
        "zona": Zona.objects.get(pk=pk),  # il form ha già cambiato `questa`
        "form": form,
        "form_nome": FormNomeZona(auto_id="equivalente_%s"),
        "form_unione": FormUnione(zona=questa, auto_id="unione_%s"),
        "gruppi": questa.gruppi.all(),
        "alias": questa.alias.all(),
        "storico": storico.di(questa)[:50],
    }
    return render(request, "organizzazione/zona.html", contesto)


@require_POST
@richiede(e_segreteria)
def aggiungi_nome(request: HttpRequest, pk: int) -> HttpResponse:
    questa = get_object_or_404(Zona, pk=pk)
    form = FormNomeZona(request.POST)
    try:
        if not form.is_valid():
            raise services.StrutturaNonValida("Scrivi un nome di al massimo 100 caratteri.")
        services.aggiungi_alias(questa, form.cleaned_data["nome"], request.user)
    except services.StrutturaNonValida as errore:
        messages.error(request, str(errore))
    else:
        messages.success(request, "Nome equivalente aggiunto.")
    return redirect("organizzazione:zona", pk)


@require_POST
@richiede(e_segreteria)
def togli_nome(request: HttpRequest, pk: int) -> HttpResponse:
    alias = get_object_or_404(AliasZona.objects.select_related("zona"), pk=pk)
    services.togli_alias(alias, request.user)
    messages.success(request, "Nome equivalente tolto.")
    return redirect("organizzazione:zona", alias.zona_id)


@require_POST
@richiede(e_segreteria)
def unisci(request: HttpRequest, pk: int) -> HttpResponse:
    questa = get_object_or_404(Zona, pk=pk)
    form = FormUnione(request.POST, zona=questa)
    try:
        if not form.is_valid():
            raise services.StrutturaNonValida("Scegli la zona che resta.")
        resta = services.unisci_zone(questa, form.cleaned_data["zona"], request.user)
    except services.StrutturaNonValida as errore:
        messages.error(request, str(errore))
        return redirect("organizzazione:zona", pk)
    messages.success(request, f"Zone unite: resta «{resta}».")
    return redirect("organizzazione:zona", resta.pk)


@richiede(e_segreteria)
def gruppi(request: HttpRequest) -> HttpResponse:
    elenco = Gruppo.objects.select_related("zona")
    testo, zona_scelta = request.GET.get("q", "").strip(), request.GET.get("zona", "")
    for parola in testo.split():
        elenco = elenco.filter(Q(nome__icontains=parola) | Q(ordinale__istartswith=parola))
    if zona_scelta.isdecimal():
        elenco = elenco.filter(zona=int(zona_scelta))
    contesto = {
        "pagina": Paginator(elenco, 50).get_page(request.GET.get("pagina")),
        "zone": Zona.objects.all(),
        "q": testo,
        "zona_scelta": zona_scelta,
    }
    return render(request, "organizzazione/gruppi.html", contesto)


@richiede(e_segreteria)
def gruppo(request: HttpRequest, pk: int) -> HttpResponse:
    questo = get_object_or_404(Gruppo.objects.select_related("zona"), pk=pk)
    if request.method == "POST":
        form = FormGruppo(request.POST)
        if form.is_valid():
            services.modifica_gruppo(questo, form.cleaned_data["attivo"], request.user)
            messages.success(request, "Gruppo aggiornato.")
            return redirect("organizzazione:gruppo", pk)
    else:
        form = FormGruppo(instance=questo)
    contesto = {"gruppo": questo, "form": form, "storico": storico.di(questo)[:50]}
    return render(request, "organizzazione/gruppo.html", contesto)
