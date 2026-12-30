"""Form delle mailing list. Le regole stanno nei servizi."""

import datetime
from typing import Any

from agesci_theme.forms import Combobox, SelettoreData
from django import forms
from django.utils import timezone

from timone.eventi.models import Evento
from timone.pubblici.models import Pubblico

from .models import MailingList
from .services import completa_indirizzo


class ListaForm(forms.Form):
    """Una lista con un pubblico: gruppo nuovo, oppure già presente su Google."""

    nome = forms.CharField(label="Nome", max_length=70)
    pubblico = forms.ModelChoiceField(
        Pubblico.objects.all(),
        label="Pubblico",
        widget=Combobox(ricerca=True, placeholder="Scegli…"),
    )
    indirizzo = forms.CharField(
        label="Indirizzo",
        max_length=200,
        help_text="La parte prima della chiocciola, con i trattini. Per i capi comincia con "
        "zona-, gruppo-, incarico- o capi-; per Rover e Scolte con rs-. Esempio: zona-hirpinia.",
    )
    profilo = forms.ChoiceField(
        label="Profilo",
        choices=MailingList.Profilo.choices,
        initial=MailingList.Profilo.AVVISI,
        help_text="Avvisi: scrivono solo i gestori e le risposte vanno al mittente. Discussione: "
        "scrivono i membri e le risposte vanno a tutti. Per Rover e Scolte solo avvisi.",
    )

    def clean_indirizzo(self) -> str:
        indirizzo = completa_indirizzo(self.cleaned_data["indirizzo"])
        return forms.EmailField().clean(indirizzo)

    def clean_nome(self) -> str:
        return " ".join(self.cleaned_data["nome"].split())


class CollegaForm(ListaForm):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.fields["indirizzo"].help_text = "L'indirizzo che il gruppo ha già su Google."


class TemporaneaForm(ListaForm):
    """Lista E/G: al posto del pubblico un evento e la data di chiusura, sempre con gli avvisi."""

    pubblico = None  # type: ignore[assignment]
    profilo = None  # type: ignore[assignment]
    evento = forms.ModelChoiceField(
        Evento.objects.filter(unito_a__isnull=True),
        label="Evento",
        widget=Combobox(ricerca=True, placeholder="Scegli…"),
    )
    data_chiusura = forms.DateField(
        label="Data di chiusura",
        widget=SelettoreData(),
        help_text="Un mese dopo questa data il gruppo su Google e tutti i dati si distruggono da "
        "soli. La data si può spostare in avanti.",
    )

    field_order = ("nome", "evento", "indirizzo", "data_chiusura")

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.fields[
            "indirizzo"
        ].help_text = (
            "La parte prima della chiocciola: comincia con eg-. Esempio: eg-campetti-2027."
        )


class FileForm(forms.Form):
    file = forms.FileField(label="Modello compilato (.xlsx)")


class ChiusuraForm(forms.Form):
    data_chiusura = forms.DateField(label="Nuova data di chiusura")

    def __init__(self, *args: Any, attuale: datetime.date, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        minima = max(attuale, timezone.localdate()) + datetime.timedelta(days=1)
        self.fields["data_chiusura"].widget = SelettoreData(data_min=minima)
