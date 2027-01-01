"""Moduli per l'invio delle email e i servizi collegati. I segreti si scrivono e non si rileggono."""

import re
from typing import Any, ClassVar

from django import forms
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.views.decorators.debug import sensitive_variables

from . import configurazione, google
from .configurazione import ACCOUNT, LUNGHEZZA_SEGRETO, Modo, inserito
from .models import Configurazione

DIMENSIONE_CHIAVE = 16 * 1024
DESTINATARI_MASSIMI = 10
CONFERMA = "conferma_invio_vero"  # non è un campo della configurazione: non va nello storico
_NOME_HOST = re.compile(
    r"(?=.{1,253}\Z)[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*",
    re.IGNORECASE,
)


def _controlla_host(valore: str) -> str:
    if valore and not _NOME_HOST.fullmatch(valore):
        raise ValidationError("Scrivi solo il nome del server, senza spazi né «https://».")
    return valore.lower()


class CampoChiave(forms.FileField):
    """Il file JSON di un account di servizio. Vale il dizionario dei soli campi utili, o None."""

    def __init__(self, **opzioni: Any) -> None:
        opzioni.setdefault("label", "Chiave dell'account di servizio")
        super().__init__(
            required=False,
            widget=forms.FileInput(attrs={"accept": ".json,application/json"}),
            **opzioni,
        )

    @sensitive_variables()
    def clean(self, data: Any, initial: Any = None) -> Any:
        file = super().clean(data)
        if not file:
            return None
        if file.size > DIMENSIONE_CHIAVE:
            raise ValidationError("Il file è troppo grande per essere una chiave.")
        try:
            testo = file.read().decode("utf-8-sig")
        except UnicodeDecodeError:
            raise ValidationError(
                "Non è il file JSON della chiave scaricato da Google Cloud."
            ) from None
        return google.leggi_chiave(testo)


class CampoSegreto(forms.CharField):
    def __init__(self, **opzioni: Any) -> None:
        opzioni.setdefault("max_length", 500)
        super().__init__(
            required=False,
            widget=forms.PasswordInput(render_value=False, attrs={"autocomplete": "new-password"}),
            **opzioni,
        )


class CampoGettone(CampoSegreto):
    """Finisce in un'intestazione HTTP: niente spazi né caratteri di controllo."""

    @sensitive_variables()
    def clean(self, value: Any) -> Any:
        valore = super().clean(value)
        if valore and not (valore.isascii() and valore.isprintable() and " " not in valore):
            raise ValidationError("Contiene spazi o caratteri non validi.")
        return valore


class ModuloConfigurazione(forms.ModelForm):
    """L'istanza è la riga bloccata da `configurazione.bloccata()`, nella stessa transazione.

    I campi con il nome di un segreto si cifrano; vuoti = resta quello di prima.
    """

    obbligatori: ClassVar[tuple[str, ...]] = ()
    modo: ClassVar[str] = ""

    class Meta:
        model = Configurazione
        fields: tuple[str, ...] = ()

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        for nome in self.obbligatori:
            self.fields[nome].required = True
        for nome in self.segreti:
            if not inserito(self.instance, nome):
                continue
            account = getattr(self.instance, ACCOUNT[nome]) if nome in ACCOUNT else ""
            chi = f"Già inserita: {account}. " if account else "Valore già inserito. "
            self.fields[
                nome
            ].help_text = f"{chi}Non si può rileggere: indicane uno solo per cambiarlo."

    @property
    def segreti(self) -> list[str]:
        return [nome for nome in self.fields if nome in configurazione.SEGRETI]

    @sensitive_variables()
    def clean(self) -> dict[str, Any]:
        dati = super().clean() or {}
        for nome in self.segreti:
            chiave = dati.get(nome) if nome in ACCOUNT else None
            if chiave and any(
                getattr(self.instance, campo) == chiave["client_email"]
                for altro, campo in ACCOUNT.items()
                if altro != nome
            ):
                self.add_error(
                    nome,
                    "Quest'account di servizio è già usato per un altro collegamento: ne serve uno "
                    "dedicato.",
                )
        return dati

    @sensitive_variables()
    def salva(self, utente: Any) -> None:
        riga, campi = self.instance, set(self.changed_data) - {CONFERMA}
        if self.modo and riga.email_modo != self.modo:
            riga.email_modo = self.modo
            campi.add("email_modo")
        for nome in self.segreti:
            valore = self.cleaned_data[nome]
            if not valore:
                continue
            if nome in ACCOUNT:
                testo = google.scrivi_chiave(valore)
                configurazione.imposta_segreto(riga, nome, testo, valore["client_email"])
            else:
                configurazione.imposta_segreto(riga, nome, valore)
        configurazione.salva(riga, campi, utente=utente)


# --- Email ----------------------------------------------------------------------------------


class ModuloEmail(ModuloConfigurazione):
    """Salvare vuol dire usare questo modo: se adesso c'è Mailpit, le email tornano a uscire davvero
    e serve una conferma. Si guarda la riga bloccata, non ciò che mostrava la pagina."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        if self.instance.email_modo == Modo.MAILPIT:
            self.fields[CONFERMA] = forms.BooleanField(
                label="Confermo: da adesso le email arrivano davvero ai destinatari",
                error_messages={
                    "required": "Adesso le email vanno a Mailpit: per tornare all'invio vero serve "
                    "la conferma."
                },
            )

    def clean_mittente_nome(self) -> str:
        nome = self.cleaned_data["mittente_nome"]
        if not nome.isprintable() or set(nome) & set('<>"\\@'):
            raise ValidationError("Il nome contiene caratteri non ammessi.")
        return nome


class GoogleForm(ModuloEmail):
    obbligatori = ("gmail_casella", "mittente_nome")
    modo = Modo.GOOGLE
    gmail_chiave = CampoChiave(
        help_text="Il file .json scaricato da Google Cloud. Timone lo conserva cifrato."
    )

    class Meta(ModuloConfigurazione.Meta):
        fields = ("gmail_casella", "mittente_nome")

    def clean_gmail_chiave(self) -> Any:
        chiave = self.cleaned_data["gmail_chiave"]
        if not chiave and not inserito(self.instance, "gmail_chiave"):
            raise ValidationError("Carica la chiave dell'account di servizio.")
        return chiave


class SmtpForm(ModuloEmail):
    obbligatori = ("smtp_server", "smtp_mittente", "mittente_nome")
    modo = Modo.SMTP
    smtp_password = CampoSegreto(label="Password", strip=False)
    field_order = ("smtp_server", "smtp_porta", "smtp_sicurezza", "smtp_utente", "smtp_password")

    class Meta(ModuloConfigurazione.Meta):
        fields = (
            "smtp_server",
            "smtp_porta",
            "smtp_sicurezza",
            "smtp_utente",
            "smtp_ehlo",
            "smtp_mittente",
            "mittente_nome",
        )

    def clean_smtp_server(self) -> str:
        return _controlla_host(self.cleaned_data["smtp_server"])

    def clean_smtp_ehlo(self) -> str:
        return _controlla_host(self.cleaned_data["smtp_ehlo"])

    @sensitive_variables()
    def clean(self) -> dict[str, Any]:
        dati = super().clean()
        if not self.errors:
            self._controlla_password(dati)
        return dati

    @sensitive_variables()
    def _controlla_password(self, dati: dict[str, Any]) -> None:
        """La password di prima vale solo per lo stesso server e lo stesso utente: altrimenti si
        potrebbe farla arrivare a un altro server."""
        utente, password = dati["smtp_utente"], dati["smtp_password"]
        cambiato = (dati["smtp_server"], utente) != (
            self.instance.smtp_server,
            self.instance.smtp_utente,
        )
        if password and not utente:
            self.add_error("smtp_utente", "Con la password serve anche l'utente.")
        elif utente and not password:
            if not inserito(self.instance, "smtp_password"):
                self.add_error("smtp_password", "Inserisci la password.")
            elif cambiato:
                self.add_error(
                    "smtp_password", "Hai cambiato server o utente: inserisci di nuovo la password."
                )

    def salva(self, utente: Any) -> None:
        if not self.cleaned_data["smtp_utente"] and inserito(self.instance, "smtp_password"):
            configurazione.imposta_segreto(self.instance, "smtp_password", "")
        super().salva(utente)


# --- Collegamenti ---------------------------------------------------------------------------


class GruppiForm(ModuloConfigurazione):
    obbligatori = ("gruppi_dominio",)
    gruppi_chiave = CampoChiave(
        help_text="Il file .json di un account usato solo per le mailing list, con il ruolo "
        "Groups Admin."
    )

    class Meta(ModuloConfigurazione.Meta):
        fields = ("gruppi_dominio", "gruppi_proprietario")

    def clean_gruppi_dominio(self) -> str:
        dominio = _controlla_host(self.cleaned_data["gruppi_dominio"])
        if "." not in dominio:
            raise ValidationError("Scrivi il dominio completo, per esempio agescicampania.net.")
        return dominio

    def clean_gruppi_proprietario(self) -> str:
        return self.cleaned_data["gruppi_proprietario"].lower()

    def clean(self) -> dict[str, Any]:
        dati = super().clean()
        casella, dominio = dati.get("gruppi_proprietario"), dati.get("gruppi_dominio")
        if casella and dominio and not casella.endswith(f"@{dominio}"):
            self.add_error("gruppi_proprietario", f"La casella deve essere del dominio {dominio}.")
        return dati


class DriveForm(ModuloConfigurazione):
    drive_chiave = CampoChiave(
        help_text="Il file .json di un account usato solo per le copie, Gestore del Drive condiviso."
    )

    class Meta(ModuloConfigurazione.Meta):
        fields = ("drive_condiviso_id",)

    def clean_drive_condiviso_id(self) -> str:
        valore = self.cleaned_data["drive_condiviso_id"]
        if valore and not re.fullmatch(r"[A-Za-z0-9_-]+", valore):
            raise ValidationError("Copia solo l'ultima parte dell'indirizzo, dopo /folders/.")
        return valore


class DistanzeForm(ModuloConfigurazione):
    distanze_chiave = CampoGettone(
        label="Chiave", help_text="Gratuita, dal sito di OpenRouteService. Si conserva cifrata."
    )


class AvvisiNewsletterForm(ModuloConfigurazione):
    onesignal_segreto = CampoGettone(
        label="Segreto",
        help_text="Uguale a quello scritto su OneSignal. Conviene farlo generare a Timone.",
    )

    def clean_onesignal_segreto(self) -> str:
        valore = self.cleaned_data["onesignal_segreto"]
        if valore and len(valore) < LUNGHEZZA_SEGRETO:
            raise ValidationError(f"Servono almeno {LUNGHEZZA_SEGRETO} caratteri.")
        return valore


class InvitiForm(ModuloConfigurazione):
    inviti_token = CampoGettone(
        label="Token", help_text="Su Sestante: Tokens → svc-timone-inviti → copia."
    )


class ErroriForm(ModuloConfigurazione):
    class Meta(ModuloConfigurazione.Meta):
        fields = ("errori_destinatari",)
        widgets = {"errori_destinatari": forms.Textarea(attrs={"rows": 4})}

    def clean_errori_destinatari(self) -> str:
        indirizzi = list(dict.fromkeys(self.cleaned_data["errori_destinatari"].split()))
        if len(indirizzi) > DESTINATARI_MASSIMI:
            raise ValidationError(f"Al massimo {DESTINATARI_MASSIMI} indirizzi.")
        for indirizzo in indirizzi:
            try:
                validate_email(indirizzo)
            except ValidationError:
                raise ValidationError(f"«{indirizzo}» non è un indirizzo email valido.") from None
        return "\n".join(indirizzi)
