import datetime
from typing import Any

from django import forms
from django.utils import timezone

from .servizi import RINVIO_MASSIMO


class RinvioForm(forms.Form):
    """Solo forma e presenza: i limiti li controlla il servizio."""

    motivo = forms.CharField(
        label="Motivo", max_length=300, widget=forms.Textarea(attrs={"rows": 2})
    )
    riparlarne_il = forms.DateField(label="Riparlarne il")

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        oggi = timezone.localdate()
        self.fields["riparlarne_il"].widget = forms.DateInput(
            format="%Y-%m-%d",
            attrs={
                "type": "date",
                "min": (oggi + datetime.timedelta(days=1)).isoformat(),
                "max": (oggi + RINVIO_MASSIMO).isoformat(),
            },
        )
