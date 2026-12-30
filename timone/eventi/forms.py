from typing import Any

from django import forms

from timone.anagrafica.models import Capo

from . import buonacaccia
from .models import Evento, ImpostazioniEventi, TipoEvento
from .services import Persona


def campo_data(etichetta: str, **opzioni: Any) -> forms.DateField:
    """Selettore di data del telefono o del browser."""
    return forms.DateField(
        label=etichetta,
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        **{"required": False, **opzioni},
    )


class EventoForm(forms.Form):
    """Creazione e correzione a mano della segreteria."""

    titolo = forms.CharField(max_length=200)
    codice = forms.CharField(label="Codice BuonaCaccia", max_length=20, required=False)
    link = forms.CharField(
        label="Link all'evento su BuonaCaccia",
        max_length=300,
        required=False,
        help_text="Basta uno tra codice e link.",
    )
    tipo = forms.ModelChoiceField(TipoEvento.objects.none(), required=False, empty_label="Scegli…")
    dal = campo_data("Dal")
    al = campo_data("Al")
    localita = forms.CharField(label="Località", max_length=150, required=False)
    centro: forms.ModelChoiceField = forms.ModelChoiceField(
        None,
        label="Centro di costo",
        empty_label="Nessuno",
        required=False,
        help_text="Facoltativo: i suoi incaricati potranno leggere il bilancio.",
    )
    scadenza_preventivo = campo_data("Scadenza preventivo")
    scadenza_consuntivo = campo_data("Scadenza consuntivo")
    socio_1 = forms.CharField(label="Codice socio capocampo 1", max_length=12, required=False)
    email_1 = forms.EmailField(
        label="Email capocampo 1", required=False, help_text="Serve solo a chi non ha un account."
    )
    socio_2 = forms.CharField(label="Codice socio capocampo 2", max_length=12, required=False)
    email_2 = forms.EmailField(
        label="Email capocampo 2", required=False, help_text="Serve solo a chi non ha un account."
    )

    def __init__(self, *args: Any, evento: Evento | None = None, **kwargs: Any) -> None:
        from timone.centri.models import CentroDiCosto

        if evento is not None:
            kwargs["initial"] = self._iniziali(evento)
        super().__init__(*args, **kwargs)
        tipi, centri = (
            TipoEvento.objects.filter(attivo=True),
            CentroDiCosto.objects.filter(attivo=True),
        )
        if evento is not None:  # restano quelli già scelti, anche se non più attivi
            tipi |= TipoEvento.objects.filter(pk=evento.tipo_id or 0)
            centri |= CentroDiCosto.objects.filter(pk=evento.centro_id or 0)
        self.fields["tipo"].queryset = tipi  # type: ignore[attr-defined]
        self.fields["centro"].queryset = centri  # type: ignore[attr-defined]

    @staticmethod
    def _iniziali(evento: Evento) -> dict[str, Any]:
        iniziali: dict[str, Any] = {
            c: getattr(evento, c)
            for c in ("titolo", "dal", "al", "localita", "scadenza_preventivo")
        }
        iniziali |= {
            "scadenza_consuntivo": evento.scadenza_consuntivo,
            "codice": evento.codice_buonacaccia or "",
            "tipo": evento.tipo_id,
            "centro": evento.centro_id,
        }
        attivi = evento.capicampo.attivi().select_related("capo__utente")  # type: ignore[attr-defined]
        for n, capocampo in enumerate(attivi, start=1):
            iniziali[f"socio_{n}"] = capocampo.capo.codice_socio
            utente = getattr(capocampo.capo, "utente", None)
            iniziali[f"email_{n}"] = utente.email if utente else ""
        return iniziali

    def clean(self) -> dict[str, Any]:
        dati = super().clean() or {}
        try:
            dati["codice"] = buonacaccia.concilia(dati.get("codice", ""), dati.get("link", ""))
        except ValueError as errore:
            self.add_error("codice", str(errore))
        self.persone: list[Persona] = []
        for n in (1, 2):
            codice, email = dati.get(f"socio_{n}"), dati.get(f"email_{n}") or ""
            if not codice:
                if email:
                    self.add_error(f"socio_{n}", "Indica anche il codice socio.")
                continue
            capo = Capo.objects.filter(codici__codice=codice, anonimizzato_il__isnull=True).first()
            if capo is None:
                self.add_error(f"socio_{n}", "Codice socio non presente in anagrafica.")
            else:
                self.persone.append(Persona(capo, email))
        return dati

    def dati_evento(self) -> dict[str, Any]:
        dati = {
            c: self.cleaned_data[c]
            for c in (
                "titolo",
                "tipo",
                "dal",
                "al",
                "localita",
                "centro",
                "scadenza_preventivo",
                "scadenza_consuntivo",
            )
        }
        return {**dati, "codice_buonacaccia": self.cleaned_data["codice"] or None}


class CaricaForm(forms.Form):
    file = forms.FileField(
        label="File degli eventi (.xlsx)",
        widget=forms.ClearableFileInput(attrs={"accept": ".xlsx"}),
    )


class EmailForm(forms.Form):
    email = forms.EmailField(label="Email per l'invito")


class TipoForm(forms.ModelForm):
    class Meta:
        model = TipoEvento
        fields = ("nome", "variante", "attivo", "ordine")
        labels = {"variante": "Versione del bilancio"}


class ImpostazioniForm(forms.ModelForm):
    """L'IBAN salvato non si rimanda mai nella pagina: il campo vuoto lo lascia com'è."""

    iban = forms.CharField(
        label="IBAN della Regione",
        required=False,
        max_length=50,
        widget=forms.TextInput(attrs={"autocomplete": "off"}),
        help_text="Lascia vuoto per non cambiarlo.",
    )
    togli_iban = forms.BooleanField(label="Togli l'IBAN salvato", required=False)

    class Meta:
        model = ImpostazioniEventi
        fields = ("intestatario_regione", "url_buonacaccia")
        labels = {"intestatario_regione": "Intestatario del conto della Regione"}

    def clean_url_buonacaccia(self) -> str:
        url = self.cleaned_data["url_buonacaccia"].strip()
        if not url.startswith("https://"):
            raise forms.ValidationError("L'indirizzo deve iniziare con https://")
        return url

    def clean_iban(self) -> str:
        from timone.bilanci.iban import normalizza

        valore = self.cleaned_data["iban"]
        try:
            return normalizza(valore) if valore else ""
        except ValueError as errore:
            raise forms.ValidationError(str(errore)) from None
