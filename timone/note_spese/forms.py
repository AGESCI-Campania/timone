"""Form del modulo. Le regole stanno nei servizi: qui solo forma e presenza dei campi."""

from typing import Any

from django import forms
from django.utils import timezone

from timone.core.denaro import da_testo, in_euro

from . import codice_fiscale, iban
from .models import CategoriaSpesa, Impostazioni, Localita, TariffaChilometrica

MAX_IMPORTO = 10_000_000  # 100.000 €: oltre è un errore di battitura


class Data(forms.DateInput):
    """Il selettore di data del telefono."""

    input_type = "date"

    def __init__(self, attrs: dict[str, Any] | None = None) -> None:
        super().__init__(attrs, format="%Y-%m-%d")


class CampoImporto(forms.CharField):
    """Testo «12,50» <-> centesimi interi."""

    widget = forms.TextInput(
        attrs={"inputmode": "decimal", "autocomplete": "off", "placeholder": "12,50"}
    )

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**{"max_length": 15, "label": "Importo in euro", **kwargs})

    def prepare_value(self, value: Any) -> Any:
        return in_euro(value).removesuffix(" €") if isinstance(value, int) else value

    def clean(self, value: Any) -> Any:
        testo = super().clean(value)
        if not testo:
            return None
        try:
            centesimi = da_testo(testo)
        except ValueError as errore:
            raise forms.ValidationError(str(errore)) from None
        if not 0 <= centesimi <= MAX_IMPORTO:
            raise forms.ValidationError("Importo fuori dai limiti ammessi.")
        return centesimi


class TestataForm(forms.Form):
    """L'evento si sceglie a parte, con la ricerca (campo `evento`)."""

    incarico = forms.CharField(
        label="Con quale incarico",
        max_length=100,
        help_text="Per esempio: capocampo, membro del Comitato, formatore.",
    )
    centro = forms.ModelChoiceField(  # type: ignore[var-annotated]
        queryset=None,
        required=False,
        label="Centro di costo",
        empty_label="Non lo so",
        help_text="È una proposta: la segreteria può cambiarlo.",
    )

    def __init__(self, *args: Any, centri: Any, incarichi: list[str], **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.fields["centro"].queryset = centri  # type: ignore[attr-defined]
        if incarichi:
            self.fields["incarico"].initial = incarichi[0]
            self.fields["incarico"].help_text = "I tuoi incarichi: " + ", ".join(incarichi) + "."


class EventoForm(forms.Form):
    titolo = forms.CharField(label="Nome dell'evento", max_length=200)
    dal = forms.DateField(label="Dal", widget=Data)
    al = forms.DateField(
        label="Al", widget=Data, required=False, help_text="Vuoto se dura un giorno."
    )
    localita = forms.CharField(label="Località", max_length=150, required=False)

    def clean(self) -> dict[str, Any]:
        dati = super().clean() or {}
        if dati.get("dal") and not dati.get("al"):
            dati["al"] = dati["dal"]
        if dati.get("dal") and dati["al"] < dati["dal"]:
            self.add_error("al", "La fine viene prima dell'inizio.")
        return dati


class EsternoForm(forms.Form):
    nome = forms.CharField(max_length=100)
    cognome = forms.CharField(max_length=100)
    codice_fiscale = forms.CharField(max_length=16, required=False)
    email = forms.EmailField(required=False)
    note = forms.CharField(
        max_length=200, required=False, help_text="Per esempio: formatore, regione Puglia."
    )


class PerAltriForm(TestataForm):
    """La segreteria sceglie se compila lei o la persona, con un link."""

    LINK, SEGRETERIA = "link", "segreteria"
    compila = forms.ChoiceField(
        label="Chi inserisce le spese",
        choices=(
            (LINK, "La persona, con un link che riceve via email"),
            (SEGRETERIA, "Io, per conto suo"),
        ),
        initial=LINK,
        widget=forms.RadioSelect,
    )
    email = forms.EmailField(
        label="Email a cui mandare il link",
        required=False,
        help_text="Vuota per usare quella già registrata. Chi ha un account riceve solo un avviso.",
    )
    messaggio = forms.CharField(
        label="Messaggio per la persona",
        max_length=500,
        required=False,
        widget=forms.Textarea(attrs={"rows": 3}),
    )
    copia = forms.BooleanField(label="Manda una copia del link alla segreteria", required=False)

    def __init__(self, *args: Any, segreteria: str, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.fields["incarico"].help_text = "Per esempio: relatore, formatore, membro dello staff."
        _campo_copia(self, segreteria)


def _campo_copia(form: forms.Form, segreteria: str) -> None:
    if segreteria:
        form.fields["copia"].help_text = f"A {segreteria}. Il codice di conferma non viene copiato."
    else:
        del form.fields["copia"]


class LinkForm(forms.Form):
    email = forms.EmailField(label="Email a cui mandare il link")
    messaggio = forms.CharField(
        label="Messaggio per la persona",
        max_length=500,
        required=False,
        widget=forms.Textarea(attrs={"rows": 3}),
    )
    copia = forms.BooleanField(label="Manda una copia del link alla segreteria", required=False)

    def __init__(self, *args: Any, segreteria: str, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        _campo_copia(self, segreteria)


class IngressoForm(forms.Form):
    informativa = forms.BooleanField(label="Ho letto l'informativa sulla privacy.")


class CodiceForm(forms.Form):
    codice = forms.CharField(
        label="Codice di 6 cifre",
        max_length=12,
        widget=forms.TextInput(attrs={"inputmode": "numeric", "autocomplete": "one-time-code"}),
    )


class CodiceFiscaleForm(forms.Form):
    codice_fiscale = forms.CharField(
        label="Codice fiscale",
        max_length=20,
        widget=forms.TextInput(attrs={"autocomplete": "off", "autocapitalize": "characters"}),
    )

    def clean_codice_fiscale(self) -> str:
        return codice_fiscale.normalizza(self.cleaned_data["codice_fiscale"])


class IdentitaForm(forms.Form):
    come = forms.CharField(
        label="Come hai verificato",
        max_length=300,
        help_text="Per esempio: telefonata del 12 marzo al numero che avevamo già.",
    )


class IbanForm(forms.Form):
    iban = forms.CharField(
        label="IBAN",
        max_length=45,
        widget=forms.TextInput(attrs={"autocomplete": "off", "autocapitalize": "characters"}),
    )
    intestatario = forms.CharField(label="Intestato a", max_length=150)
    anche_profilo = forms.BooleanField(
        label="Usalo anche per le prossime note", required=False, initial=True
    )

    def __init__(self, *args: Any, profilo: bool = False, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        if profilo:
            del self.fields["anche_profilo"]

    def clean_iban(self) -> str:
        return iban.normalizza(self.cleaned_data["iban"])


class SpesaForm(forms.Form):
    data = forms.DateField(label="Data", widget=Data)  # type: ignore[assignment]
    importo = CampoImporto()
    tratta = forms.CharField(
        label="Tratta", max_length=200, help_text="Per esempio: Napoli – Roma."
    )
    descrizione = forms.CharField(label="Descrizione", max_length=500, required=False)

    def __init__(self, *args: Any, categoria: CategoriaSpesa, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.fields["data"].widget.attrs["max"] = timezone.localdate().isoformat()
        if not categoria.richiede_tratta:
            del self.fields["tratta"]
        self.fields["descrizione"].required = categoria.richiede_descrizione


class ViaggioForm(forms.Form):
    """Partenza, arrivo e passeggeri dall'anagrafica si scelgono con la ricerca."""

    partenza = forms.ModelChoiceField(queryset=Localita.objects.all())
    arrivo = forms.ModelChoiceField(queryset=Localita.objects.all())
    data = forms.DateField(label="Data", widget=Data)  # type: ignore[assignment]
    targa = forms.CharField(
        label="Targa",
        max_length=15,
        widget=forms.TextInput(attrs={"autocapitalize": "characters", "autocomplete": "off"}),
    )
    altri = forms.CharField(
        label="Altri passeggeri, a nome libero",
        required=False,
        max_length=600,
        help_text="Chi non è nell'anagrafica. Separa i nomi con una virgola.",
    )

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.fields["data"].widget.attrs["max"] = timezone.localdate().isoformat()
        for campo in ("partenza", "arrivo"):
            self.fields[campo].error_messages = {
                "required": "Cerca il comune e sceglilo dall'elenco.",
                "invalid_choice": "Cerca il comune e sceglilo dall'elenco.",
            }

    def clean_altri(self) -> list[str]:
        nomi = [" ".join(n.split()) for n in self.cleaned_data["altri"].split(",") if n.strip()]
        if len(nomi) > 8 or any(len(n) > 200 for n in nomi):
            raise forms.ValidationError("Troppi nomi, o nomi troppo lunghi.")
        return nomi


class RitornoForm(forms.Form):
    data = forms.DateField(label="Data del ritorno", widget=Data)  # type: ignore[assignment]


class GiustificativoForm(forms.Form):
    file = forms.FileField(
        label="Foto o PDF",
        widget=forms.ClearableFileInput(attrs={"accept": "image/*,.heic,.heif,application/pdf"}),
        help_text="Al massimo 10 MB. Si devono leggere data, importo e fornitore.",
    )
    righe = forms.ModelMultipleChoiceField(  # type: ignore[var-annotated]
        queryset=None, label="Spese che copre", widget=forms.CheckboxSelectMultiple
    )

    def __init__(self, *args: Any, righe: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.fields["righe"].queryset = righe  # type: ignore[attr-defined]


class InvioForm(forms.Form):
    dichiarazione = forms.BooleanField()

    def __init__(self, *args: Any, testo: str, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.fields["dichiarazione"].label = f"{testo}."


class MotivoForm(forms.Form):
    motivo = forms.CharField(max_length=1000, widget=forms.Textarea(attrs={"rows": 3}))


class RilievoForm(MotivoForm):
    riga = forms.ModelChoiceField(queryset=None, label="Spesa", empty_label=None)  # type: ignore[var-annotated]
    field_order = ("riga", "motivo")

    def __init__(self, *args: Any, righe: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.fields["riga"].queryset = righe  # type: ignore[attr-defined]


class ImportoForm(MotivoForm):
    importo = CampoImporto(
        label="Importo riconosciuto in euro", help_text="Zero se non si riconosce."
    )
    field_order = ("importo", "motivo")


class KmForm(MotivoForm):
    km = forms.DecimalField(
        label="Chilometri", max_digits=6, decimal_places=1, min_value=0, localize=True
    )
    field_order = ("km", "motivo")


class CentroForm(forms.Form):
    centro = forms.ModelChoiceField(queryset=None, label="Centro di costo", empty_label=None)  # type: ignore[var-annotated]

    def __init__(self, *args: Any, centri: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.fields["centro"].queryset = centri  # type: ignore[attr-defined]


class PagamentoForm(forms.Form):
    """`importo_visto`: l'importo mostrato nella pagina, per fermarsi se intanto è cambiato."""

    data = forms.DateField(label="Data del bonifico", widget=Data)  # type: ignore[assignment]
    riferimento = forms.CharField(
        label="Riferimento", max_length=60, help_text="Il codice CRO o TRN del bonifico."
    )
    importo_visto = forms.IntegerField(widget=forms.HiddenInput, required=False)

    def __init__(self, *args: Any, senza_bonifico: bool = False, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.fields["data"].widget.attrs["max"] = timezone.localdate().isoformat()
        if senza_bonifico:
            self.fields["data"].label = "Data di chiusura"
            del self.fields["riferimento"]


class RestituzioneForm(PagamentoForm):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.fields["data"].label = "Data della restituzione"
        self.fields["riferimento"].help_text = "Il riferimento del bonifico ricevuto."


class AnticipoForm(forms.Form):
    """L'evento e, per la segreteria, il beneficiario si scelgono a parte, con la ricerca."""

    importo = CampoImporto(label="Quanto ti serve, in euro")
    scopo = forms.CharField(
        label="A che cosa serve",
        max_length=500,
        widget=forms.Textarea(attrs={"rows": 3}),
        help_text="Per esempio: caparra della casa, materiale per le attività.",
    )
    centro = forms.ModelChoiceField(  # type: ignore[var-annotated]
        queryset=None,
        required=False,
        label="Centro di costo",
        empty_label="Non lo so",
        help_text="È una proposta: la segreteria può cambiarlo.",
    )
    iban = forms.CharField(
        label="IBAN",
        max_length=45,
        required=False,
        widget=forms.TextInput(attrs={"autocomplete": "off", "autocapitalize": "characters"}),
    )
    intestatario = forms.CharField(label="Intestato a", max_length=150, required=False)

    def __init__(self, *args: Any, centri: Any, per_altri: bool = False, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.fields["centro"].queryset = centri  # type: ignore[attr-defined]
        if per_altri:
            self.fields["importo"].label = "Importo in euro"
            self.fields["iban"].help_text = "Vuoto per usare quello già salvato della persona."

    def clean_iban(self) -> str:
        valore = self.cleaned_data["iban"]
        return iban.normalizza(valore) if valore else ""


class AnticipoImportoForm(MotivoForm):
    importo = CampoImporto(label="Importo riconosciuto in euro")
    field_order = ("importo", "motivo")


class ImpostazioniForm(forms.ModelForm):
    class Meta:
        model = Impostazioni
        fields = ("regola", "originali")
        widgets = {"regola": forms.RadioSelect}


class RiepilogoForm(forms.Form):
    NOMI_GIORNI = (
        (0, "Lunedì"),
        (1, "Martedì"),
        (2, "Mercoledì"),
        (3, "Giovedì"),
        (4, "Venerdì"),
        (5, "Sabato"),
        (6, "Domenica"),
    )
    giorni = forms.TypedMultipleChoiceField(
        label="Giorni",
        choices=NOMI_GIORNI,
        coerce=int,
        required=False,
        widget=forms.CheckboxSelectMultiple,
        help_text="Nessun giorno scelto: il riepilogo non parte.",
    )
    ora = forms.TypedChoiceField(
        label="Dalle ore", choices=[(h, f"{h}:00") for h in range(24)], coerce=int
    )


class CategoriaForm(forms.ModelForm):
    class Meta:
        model = CategoriaSpesa
        fields = (
            "nome",
            "padre",
            "calcolo",
            "richiede_giustificativo",
            "richiede_tratta",
            "richiede_descrizione",
            "ordine",
            "attiva",
        )
        labels = {"padre": "Sotto la categoria"}
        help_texts = {"ordine": "Dal più piccolo al più grande."}

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        if self.instance.pk and self.instance.righe.exists():
            # Le note già compilate non devono cambiare modo di calcolare
            self.fields["calcolo"].disabled = True


class TariffaForm(forms.ModelForm):
    class Meta:
        model = TariffaChilometrica
        fields = ("fascia", "centesimi_km", "dal", "al")
        widgets = {"dal": Data, "al": Data}
        help_texts = {
            "centesimi_km": "Per 0,30 € scrivi 30.",
            "al": "Vuoto se è ancora in vigore. Prima di una tariffa nuova chiudi la vecchia.",
        }
