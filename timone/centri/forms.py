from typing import Any

from django import forms

from timone.core.anno import anno_scout, etichetta
from timone.core.denaro import da_testo, in_euro

from .models import CentroDiCosto


def scelte_anno() -> list[tuple[int, str]]:
    """Dall'anno prossimo (per preparare i budget) a tre anni fa."""
    corrente = anno_scout()
    return [(a, etichetta(a)) for a in range(corrente + 1, corrente - 4, -1)]


class CampoImporto(forms.CharField):
    """Testo «1.234,50» <-> centesimi interi."""

    widget = forms.TextInput(attrs={"inputmode": "decimal", "autocomplete": "off"})

    def __init__(self, *, minimo: int = 0, massimo: int = 10**12, **kwargs: Any) -> None:
        self.minimo, self.massimo = minimo, massimo
        super().__init__(**{"max_length": 20, **kwargs})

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
        if not self.minimo <= centesimi <= self.massimo:
            raise forms.ValidationError("Importo fuori dai limiti ammessi.")
        return centesimi


class CentroForm(forms.ModelForm):
    class Meta:
        model = CentroDiCosto
        fields = ("codice", "nome", "padre", "attivo")
        labels = {"padre": "Sotto il centro", "attivo": "Si può usare per nuove spese"}
        help_texts = {
            "codice": "Breve e senza doppioni, per esempio ORG o EG-SPEC.",
            "padre": "Facoltativo. Serve solo a ordinare: i budget non si sommano.",
        }


class BudgetForm(forms.Form):
    importo = CampoImporto(
        label="Budget dell'anno", required=False, help_text="Vuoto se non è ancora stato deciso."
    )
    speso_prima = CampoImporto(
        label="Già speso prima di Timone",
        required=False,
        help_text="Spese dello stesso anno pagate fuori da Timone: contano come già spese.",
    )


class IncaricatoForm(forms.Form):
    cerca = forms.CharField(label="Nome, cognome o codice socio", max_length=100)


class ImportForm(forms.Form):
    anno = forms.TypedChoiceField(label="Anno scout dei budget", coerce=int)
    file = forms.FileField(
        label="File Excel",
        widget=forms.ClearableFileInput(attrs={"accept": ".xlsx"}),
    )

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.fields["anno"].choices = scelte_anno()  # type: ignore[attr-defined]
        self.fields["anno"].initial = anno_scout()

    def clean_file(self) -> Any:
        file = self.cleaned_data["file"]
        if file.size > 2 * 1024 * 1024:
            raise forms.ValidationError("Il file supera i 2 MB.")
        return file
