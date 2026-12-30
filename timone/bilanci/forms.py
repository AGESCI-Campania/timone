from decimal import Decimal
from typing import Any

from django import forms

from timone.core.denaro import da_testo, in_euro
from timone.eventi.forms import campo_data
from timone.eventi.models import Evento, TipoEvento

from .calcolo import quadro
from .models import Bilancio, DatiSegreteria, RigaPrimaNota
from .voci import Conto, Fase, entrate, scelte_causale

CENTESIMI_MASSIMI = 100_000_000  # 1 milione di euro: oltre è un errore di battitura


class CampoImporto(forms.CharField):
    """Importo in euro scritto all'italiana; il valore pulito è in centesimi interi."""

    def __init__(self, **kwargs: Any) -> None:
        kwargs.setdefault("max_length", 20)
        super().__init__(**kwargs)
        self.widget.attrs.update({"inputmode": "decimal", "autocomplete": "off"})

    def prepare_value(self, value: Any) -> Any:
        return in_euro(value).removesuffix(" €") if isinstance(value, int) else value

    def clean(self, value: Any) -> int:
        testo = super().clean(value)
        if not testo:
            return 0
        try:
            centesimi = da_testo(testo)
        except ValueError as errore:
            raise forms.ValidationError(str(errore)) from None
        if centesimi < 0:
            raise forms.ValidationError("L'importo non può essere negativo.")
        if centesimi > CENTESIMI_MASSIMI:
            raise forms.ValidationError("L'importo è troppo alto.")
        return centesimi


class RigaForm(forms.Form):
    descrizione = forms.CharField(max_length=200)
    costo_unitario_cent = CampoImporto(label="Costo unitario (€)")
    quantita = forms.DecimalField(
        label="Quantità",
        min_value=Decimal("0.01"),
        max_digits=8,
        decimal_places=2,
        initial=1,
        localize=True,
        widget=forms.TextInput(attrs={"inputmode": "decimal", "autocomplete": "off"}),
    )
    causale = forms.ChoiceField(label="Voce", choices=[("", "Scegli…"), *scelte_causale()])
    conto = forms.ChoiceField(label="Pagata con", choices=Conto.choices, initial=Conto.CASSA)

    def __init__(
        self,
        *args: Any,
        fase: str,
        riga: RigaPrimaNota | None = None,
        dopo: RigaPrimaNota | None = None,
        **kwargs: Any,
    ) -> None:
        if riga is not None:
            kwargs["initial"] = {
                c: getattr(riga, c)
                for c in ("descrizione", "costo_unitario_cent", "quantita", "causale", "conto")
            }
            kwargs["initial"]["quantita"] = riga.quantita.normalize()
        elif dopo is not None:  # riga appena aggiunta: stessa voce e stesso conto
            kwargs["initial"] = {"causale": dopo.causale, "conto": dopo.conto}
        super().__init__(*args, **kwargs)
        if dopo is not None:
            self.fields["descrizione"].widget.attrs["autofocus"] = True
        if fase == Fase.PREVENTIVO:
            del self.fields["conto"]


class EntrateForm(forms.Form):
    """Un gruppo di campi per ogni voce della versione del bilancio."""

    def __init__(self, *args: Any, bilancio: Bilancio, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.consuntivo = bilancio.fase == Fase.CONSUNTIVO
        attuale = quadro(bilancio)
        self.definizioni = entrate(attuale.variante, bilancio.fase)
        for d in self.definizioni:
            riga = attuale.entrata(d.voce)
            assert riga is not None
            nome = d.voce.value
            if d.a_quota:
                self.fields[f"{nome}-numero"] = forms.IntegerField(
                    label="Numero",
                    min_value=0,
                    max_value=100_000,
                    required=False,
                    initial=riga.numero,
                    widget=forms.NumberInput(attrs={"inputmode": "numeric"}),
                )
                self.fields[f"{nome}-quota_cent"] = CampoImporto(
                    label="Quota (€)", required=False, initial=riga.quota
                )
                if self.consuntivo:
                    self.fields[f"{nome}-conto"] = forms.ChoiceField(
                        label="Incassata in",
                        choices=Conto.choices,
                        initial=riga.conto or Conto.CASSA,
                    )
                continue
            if d.altra:
                self.fields[f"{nome}-descrizione"] = forms.CharField(
                    label="Quale entrata",
                    max_length=150,
                    required=False,
                    initial=riga.descrizione,
                )
            divisa = self.consuntivo and d.altra
            self.fields[f"{nome}-cassa_cent"] = CampoImporto(
                label="In cassa (€)" if divisa else "Importo (€)",
                required=False,
                initial=riga.cassa,
            )
            if divisa:
                self.fields[f"{nome}-banca_cent"] = CampoImporto(
                    label="In banca (€)", required=False, initial=riga.banca
                )
        self.fields["note"] = forms.CharField(
            label="Note",
            max_length=2000,
            required=False,
            initial=bilancio.note,
            widget=forms.Textarea(attrs={"rows": 3}),
        )
        if self.consuntivo and attuale.variante == TipoEvento.Variante.METODO:
            self.fields["note_fatture"] = forms.CharField(
                label="Fatture o acquisti pagati dalla segreteria",
                max_length=1000,
                required=False,
                initial=bilancio.note_fatture,
                widget=forms.Textarea(attrs={"rows": 2}),
            )

    def gruppi(self) -> list[dict[str, Any]]:
        return [
            {
                "definizione": d,
                "campi": [self[n] for n in self.fields if n.startswith(f"{d.voce.value}-")],
            }
            for d in self.definizioni
        ]

    def campi_note(self) -> list[Any]:
        return [self[n] for n in ("note_fatture", "note") if n in self.fields]

    def clean(self) -> dict[str, Any]:
        dati = super().clean() or {}
        for d in self.definizioni:
            if not d.altra:
                continue
            nome = d.voce.value
            importo = (dati.get(f"{nome}-cassa_cent") or 0) + (dati.get(f"{nome}-banca_cent") or 0)
            if importo and not dati.get(f"{nome}-descrizione"):
                self.add_error(f"{nome}-descrizione", "Specifica di quale entrata si tratta.")
        return dati

    def voci(self) -> dict[str, dict[str, Any]]:
        esito: dict[str, dict[str, Any]] = {d.voce.value: {} for d in self.definizioni}
        for nome, valore in self.cleaned_data.items():
            voce, _, campo = nome.partition("-")
            if voce in esito and campo:
                esito[voce][campo] = valore or ("" if campo in ("descrizione", "conto") else 0)
        return esito


class DatiEventoForm(forms.Form):
    """I dati che può completare chi compila (D-41)."""

    tipo = forms.ModelChoiceField(
        TipoEvento.objects.none(), label="Tipo di evento", empty_label="Scegli…"
    )
    dal = campo_data("Dal", required=True)
    al = campo_data("Al", required=True)
    localita = forms.CharField(label="Località", max_length=150)

    def __init__(self, *args: Any, evento: Evento, **kwargs: Any) -> None:
        kwargs["initial"] = {
            "tipo": evento.tipo_id,
            "dal": evento.dal,
            "al": evento.al,
            "localita": evento.localita,
        }
        super().__init__(*args, **kwargs)
        self.fields["tipo"].queryset = TipoEvento.objects.filter(  # type: ignore[attr-defined]
            attivo=True
        ) | TipoEvento.objects.filter(pk=evento.tipo_id or 0)

    def clean(self) -> dict[str, Any]:
        dati = super().clean() or {}
        if dati.get("dal") and dati.get("al") and dati["al"] < dati["dal"]:
            self.add_error("al", "La fine viene prima dell'inizio.")
        return dati


class DelegaForm(forms.Form):
    codice = forms.CharField(label="Codice socio", max_length=12)
    cognome = forms.CharField(max_length=100)


class RiapriForm(forms.Form):
    motivo = forms.CharField(max_length=500, widget=forms.Textarea(attrs={"rows": 2}))


class IntegrazioneForm(forms.Form):
    """Solo con l'evento in perdita. Mai precompilato (D-44)."""

    iban = forms.CharField(
        label="IBAN su cui ricevere la differenza",
        max_length=50,
        widget=forms.TextInput(attrs={"autocomplete": "off", "autocapitalize": "characters"}),
    )
    intestatario = forms.CharField(label="Intestatario del conto", max_length=150)


class FondiForm(forms.Form):
    def __init__(self, *args: Any, importi: dict[int, int], **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        for tipo in TipoEvento.objects.filter(attivo=True):
            self.fields[f"tipo-{tipo.pk}"] = CampoImporto(
                label=tipo.nome, required=False, initial=importi.get(tipo.pk, 0)
            )

    def importi(self) -> dict[int, int]:
        return {int(n.removeprefix("tipo-")): v for n, v in self.cleaned_data.items()}


class DatiSegreteriaForm(forms.Form):
    def __init__(self, *args: Any, dati: DatiSegreteria, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        for campo in DatiSegreteria._meta.fields:
            if campo.name.endswith("_cent"):
                etichetta = str(campo.verbose_name)
                self.fields[campo.name] = CampoImporto(
                    label=etichetta[0].upper() + etichetta[1:],
                    required=False,
                    initial=getattr(dati, campo.name),
                )
