from django import forms

from .models import Impostazioni, TestoEmail, VersioneInformativa
from .testi import ModelloTesto, controlla


class ImpostazioniForm(forms.ModelForm):
    class Meta:
        model = Impostazioni
        fields = ("email_segreteria", "richieste_accesso_aperte")


class TestoEmailForm(forms.ModelForm):
    class Meta:
        model = TestoEmail
        fields = ("oggetto", "corpo")
        labels = {"corpo": "Testo"}
        widgets = {"corpo": forms.Textarea(attrs={"rows": 14})}

    def __init__(self, *args, modello: ModelloTesto, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.modello = modello

    def clean(self):
        dati = super().clean() or {}
        if "oggetto" in dati and "corpo" in dati:
            for errore in controlla(self.modello, dati["oggetto"], dati["corpo"]):
                self.add_error(None, errore)
        return dati


class InformativaForm(forms.ModelForm):
    class Meta:
        model = VersioneInformativa
        fields = ("testo",)
        widgets = {"testo": forms.Textarea(attrs={"rows": 30})}


def chiave(valore: str | None) -> int:
    """La chiave scelta in una pagina; 0, che non esiste, se non è un numero."""
    return int(valore) if valore and valore.isdecimal() and len(valore) < 19 else 0
