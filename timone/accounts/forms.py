import datetime
from typing import Any

from django import forms

from timone.anagrafica.models import Capo
from timone.centri.models import CentroDiCosto

from . import ruoli
from .models import Ruolo, User


class CampoCodiceSocio(forms.RegexField):
    def __init__(self, etichetta: str = "Codice socio") -> None:
        super().__init__(
            r"^\d{1,12}$",
            label=etichetta,
            error_messages={"invalid": "Scrivi solo le cifre."},
            widget=forms.TextInput(attrs={"inputmode": "numeric"}),
        )


def _data(etichetta: str, **opzioni: Any) -> forms.DateField:
    # Il campo data del browser vuole il formato ISO, anche con le impostazioni italiane
    widget = forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")
    return forms.DateField(label=etichetta, widget=widget, **opzioni)


class RichiestaAccessoForm(forms.Form):
    codice_socio = CampoCodiceSocio()
    email_buonastrada = forms.EmailField(
        label="Email che hai su BuonaStrada",
        help_text="Serve per riconoscerti: deve essere quella registrata dal tuo gruppo.",
    )
    email_accesso = forms.EmailField(
        label="Email per l'accesso, se diversa",
        required=False,
        help_text="Compilala solo se vuoi entrare con un altro indirizzo. "
        "Altrimenti useremo l'email di BuonaStrada.",
    )


class CollegamentoForm(forms.Form):
    codice_socio = CampoCodiceSocio()


class EmailAvvisiForm(forms.Form):
    email = forms.EmailField(
        label="Email per gli avvisi",
        required=False,
        help_text="Lascia vuoto per usare l'email di accesso.",
    )


class RuoloForm(forms.Form):
    tipo = forms.ChoiceField(
        label="Ruolo", choices=[(t.value, t.label) for t in ruoli.RUOLI_LOCALI]
    )
    centro = forms.ModelChoiceField(
        CentroDiCosto.objects.filter(attivo=True),
        label="Centro di costo",
        required=False,
        help_text="Solo per gli incaricati di centro di costo.",
    )
    dal = _data("Dal", initial=datetime.date.today)
    al = _data("Al", required=False, help_text="Vuoto = senza scadenza.")
    email = forms.EmailField(label="Email per l'accesso")

    def __init__(self, *args: Any, capo: Capo, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        if User.objects.filter(capo=capo).exists():
            del self.fields["email"]
        else:
            self.fields["email"].initial = capo.email


class DelegaForm(forms.Form):
    ruolo = forms.ModelChoiceField(Ruolo.objects.none(), label="Ruolo da delegare")
    codice_socio = CampoCodiceSocio("Codice socio della persona a cui dai la delega")
    cognome = forms.CharField(label="Cognome della persona a cui dai la delega", max_length=100)
    al = _data("Ultimo giorno della delega")

    def __init__(self, *args: Any, utente: User, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        miei = [r.pk for r in ruoli.delegabili(utente)]
        campo = self.fields["ruolo"]
        assert isinstance(campo, forms.ModelChoiceField)
        campo.queryset = Ruolo.objects.filter(pk__in=miei).select_related("centro")
        campo.label_from_instance = ruoli.descrivi  # type: ignore[method-assign, assignment]

    def clean(self) -> dict[str, Any]:
        """Codice e cognome insieme: la pagina non serve a scoprire di chi è un codice."""
        dati = super().clean() or {}
        if "codice_socio" in dati and "cognome" in dati:
            dati["capo"] = (
                Capo.objects.attivi()
                .filter(
                    codici__codice=dati["codice_socio"], cognome__iexact=dati["cognome"].strip()
                )
                .first()
            )
            if dati["capo"] is None:
                self.add_error(None, "Nessun capo attivo con questo codice socio e cognome.")
        return dati


class EmailForm(forms.Form):
    email = forms.EmailField(label="Nuova email di accesso")
