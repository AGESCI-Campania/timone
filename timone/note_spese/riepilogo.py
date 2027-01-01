"""La sezione «Note spese» di Impostazioni: giorni e ora del riepilogo per email."""

from typing import Any

from timone.core.impostazioni import Stato

from .forms import RiepilogoForm
from .models import Impostazioni
from .promemoria import cambia_riepilogo


def stato() -> Stato:
    attuali = Impostazioni.correnti()
    nomi = dict(RiepilogoForm.NOMI_GIORNI)
    giorni = [nomi[g].lower() for g in sorted(attuali.riepilogo_giorni) if g in nomi]
    if not giorni:
        return Stato("Riepilogo spento")
    elenco = " e ".join(filter(None, [", ".join(giorni[:-1]), giorni[-1]]))
    return Stato(f"Riepilogo: {elenco} dalle {attuali.riepilogo_ora}")


def modulo(dati: Any) -> RiepilogoForm:
    attuali = Impostazioni.correnti()
    return RiepilogoForm(
        dati, initial={"giorni": attuali.riepilogo_giorni, "ora": attuali.riepilogo_ora}
    )


def salva(form: RiepilogoForm, utente: Any) -> None:
    cambia_riepilogo(utente, **form.cleaned_data)
