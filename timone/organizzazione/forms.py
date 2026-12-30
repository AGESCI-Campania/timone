from django import forms

from .models import Gruppo, Zona


class FormZona(forms.ModelForm):
    class Meta:
        model = Zona
        fields = ("nome", "attiva")
        help_texts = {
            "nome": "Se lo cambi, il nome di prima resta come nome equivalente per gli import."
        }

    # L'unicità la controlla il servizio, anche sui nomi equivalenti
    def validate_unique(self) -> None:
        pass


class FormNomeZona(forms.Form):
    nome = forms.CharField(max_length=100)


class FormUnione(forms.Form):
    zona = forms.ModelChoiceField(Zona.objects.none(), label="Zona che resta")

    def __init__(self, *args, zona: Zona, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        campo = self.fields["zona"]
        assert isinstance(campo, forms.ModelChoiceField)
        campo.queryset = Zona.objects.exclude(pk=zona.pk)


class FormGruppo(forms.ModelForm):
    class Meta:
        model = Gruppo
        fields = ("attivo",)
