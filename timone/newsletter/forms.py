from django import forms
from django.core.exceptions import ValidationError

from .models import AppOneSignal


class AppForm(forms.ModelForm):
    chiave = forms.CharField(
        label="Chiave dell'app",
        required=False,
        strip=True,
        max_length=500,
        widget=forms.PasswordInput(render_value=False, attrs={"autocomplete": "off"}),
    )

    class Meta:
        model = AppOneSignal
        fields = ("nome", "app_id", "destinatari")
        help_texts = {
            "nome": "Come la chiamiamo in Timone, per esempio «Newsletter capi».",
            "app_id": "Su OneSignal: Settings → Keys & IDs → App ID.",
            "destinatari": "Capi oppure Rover e Scolte: in un'app non stanno mai insieme.",
        }

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.fields["chiave"].help_text = (
            "Già inserita. Non si può rileggere: scrivila solo per cambiarla."
            if self.instance.chiave_cifrata
            else "Si vede una volta sola su OneSignal. Timone la conserva cifrata e non la mostra più."
        )

    def clean_chiave(self) -> str:
        chiave = self.cleaned_data["chiave"]
        if chiave.startswith("os_v2_org_"):
            raise ValidationError(
                "Questa è la chiave dell'organizzazione: serve quella della singola app."
            )
        if chiave and not (chiave.isascii() and chiave.isprintable() and " " not in chiave):
            raise ValidationError("La chiave contiene spazi o caratteri non validi.")
        return chiave
