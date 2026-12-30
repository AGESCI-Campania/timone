import uuid

from django import forms
from django.core.files.uploadedfile import UploadedFile
from django.utils import timezone

from timone.core.anno import anno_scout, fine

from .importazione import DIMENSIONE_MASSIMA
from .models import BeneficiarioEsterno, Incarico, TipoIncarico


def _data(etichetta: str, **opzioni) -> forms.DateField:
    return forms.DateField(
        label=etichetta,
        widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
        **opzioni,
    )


class FormImport(forms.Form):
    file = forms.FileField(
        label="File «Ricerca Soci» di BuonaStrada",
        widget=forms.ClearableFileInput(attrs={"accept": ".csv,text/csv"}),
        help_text="Il CSV così come si scarica, senza aprirlo e salvarlo con un altro programma.",
    )

    def clean_file(self) -> bytes:
        file: UploadedFile = self.cleaned_data["file"]
        if (file.size or 0) > DIMENSIONE_MASSIMA:
            raise forms.ValidationError("Il file è troppo grande: esporta una zona alla volta.")
        return file.read()


class FormIncarico(forms.Form):
    dal = _data("Dal", initial=timezone.localdate)
    al = _data(
        "Al",
        required=False,
        initial=lambda: fine(anno_scout()),
        help_text="Proposta la fine dell'anno scout. Vuota: senza data di fine.",
    )


class FormFineIncarico(forms.ModelForm):
    al = _data("Al", required=False, help_text="Vuota: senza data di fine.")

    class Meta:
        model = Incarico
        fields = ("al",)

    def _post_clean(self) -> None:
        """Le regole le controlla il servizio, che rilegge l'incarico con il blocco."""


class FormTipo(forms.ModelForm):
    class Meta:
        model = TipoIncarico
        fields = ("nome", "posti", "settore", "ordine", "attivo")
        labels = {"settore": "È un settore", "attivo": "In uso"}
        help_texts = {
            "posti": "Per un settore: una persona sola, oppure un posto maschile e uno femminile.",
            "ordine": "I numeri più bassi compaiono prima.",
        }

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        if self.instance.di_sistema:
            for campo in ("posti", "settore", "attivo"):
                del self.fields[campo]

    def clean(self) -> dict:
        dati = super().clean() or {}
        if dati.get("settore") and dati.get("posti") == TipoIncarico.Posti.LIBERO:
            self.add_error("posti", "Un settore ha una persona sola o due posti.")
        if not self.instance.pk:
            # Mai ricavato dal nome: alcuni codici danno un ruolo
            self.instance.codice = f"tipo-{uuid.uuid4().hex[:12]}"
        return dati


class FormEsterno(forms.ModelForm):
    class Meta:
        model = BeneficiarioEsterno
        fields = ("nome", "cognome", "codice_fiscale", "email", "note", "attivo")
        labels = {"attivo": "In uso"}
        help_texts = {
            "note": "Per esempio: formatore di un'altra regione. Non scrivere l'IBAN.",
        }

    def clean_codice_fiscale(self) -> str:
        return self.cleaned_data["codice_fiscale"].replace(" ", "").upper()

    def clean(self) -> dict:
        dati = super().clean() or {}
        fiscale = dati.get("codice_fiscale")
        if fiscale:
            uguali = BeneficiarioEsterno.objects.filter(
                codice_fiscale=fiscale, anonimizzato_il__isnull=True
            ).exclude(pk=self.instance.pk)
            if uguali.exists():
                self.add_error("codice_fiscale", "È già registrato con questo codice fiscale.")
        return dati


class FormAltroCodice(forms.Form):
    codice = forms.RegexField(
        r"^\s*[0-9]{1,12}\s*$",
        label="Altro codice socio della stessa persona",
        error_messages={"invalid": "Il codice socio è un numero."},
    )

    def clean_codice(self) -> str:
        return self.cleaned_data["codice"].strip()
