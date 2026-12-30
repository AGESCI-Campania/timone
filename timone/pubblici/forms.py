"""Form dei pubblici: ogni blocco di criteri è un form, le alternative un formset."""

from typing import Any

from agesci_theme.forms import ComboboxMultiplo
from django import forms

from timone.anagrafica.models import TipoIncarico
from timone.core.anno import anno_scout, etichetta
from timone.organizzazione.models import Gruppo, Zona

from .criteri import CORRENTE, MASSIMO_BLOCCHI
from .models import Pubblico

ANNI_PASSATI = 5


class PubblicoForm(forms.ModelForm):
    class Meta:
        model = Pubblico
        fields = ("nome", "destinatari")
        help_texts = {
            "destinatari": "Capi (comunità capi) oppure Rover e Scolte: non si mescolano mai."
        }


def _tendina(vuoto: str) -> ComboboxMultiplo:
    return ComboboxMultiplo(placeholder=vuoto, ricerca=True)


def _anno(valore: str) -> int | str:
    return valore if valore == CORRENTE else int(valore)


class BloccoForm(forms.Form):
    """Criteri che valgono tutti insieme. Un campo vuoto non limita."""

    zona = forms.TypedMultipleChoiceField(
        label="Zona", coerce=int, required=False, widget=_tendina("Tutte")
    )
    gruppo = forms.TypedMultipleChoiceField(
        label="Gruppo", coerce=int, required=False, widget=_tendina("Tutti")
    )
    anno = forms.TypedMultipleChoiceField(
        label="Anno scout", coerce=_anno, required=False, widget=_tendina("Tutti")
    )
    incarico = forms.TypedMultipleChoiceField(
        label="Incarico regionale", coerce=int, required=False, widget=_tendina("Nessun limite")
    )

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        corrente = anno_scout()
        scelte: dict[str, list[tuple[Any, str]]] = {
            "zona": [(z.pk, z.nome) for z in Zona.objects.all()],
            "gruppo": [
                (g.pk, f"{g.nome} ({g.zona})" if g.zona else g.nome)
                for g in Gruppo.objects.select_related("zona")
            ],
            "anno": [
                (CORRENTE, "In corso (si aggiorna da solo)"),
                *((a, etichetta(a)) for a in range(corrente + 1, corrente - ANNI_PASSATI, -1)),
            ],
            "incarico": [(t.pk, t.nome) for t in TipoIncarico.objects.all()],
        }
        for nome, voci in scelte.items():
            self.fields[nome].choices = voci  # type: ignore[attr-defined]

    @property
    def blocco(self) -> dict[str, list]:
        return {campo: valori for campo, valori in self.cleaned_data.items() if valori}


BlocchiFormSet = forms.formset_factory(
    BloccoForm, extra=0, min_num=1, max_num=MASSIMO_BLOCCHI, absolute_max=MASSIMO_BLOCCHI
)


def criteri_da(formset: Any) -> dict[str, list]:
    """Le alternative lasciate vuote si ignorano; tutte vuote = tutti i destinatari."""
    blocchi = [form.blocco for form in formset.forms if form.blocco]
    return {"blocchi": blocchi} if blocchi else {}


class CaricaGiovaniForm(forms.Form):
    file = forms.FileField(
        label="File della Ricerca Soci (CSV)",
        help_text="Il file di BuonaStrada così com'è, senza aprirlo e risalvarlo con Excel.",
    )
