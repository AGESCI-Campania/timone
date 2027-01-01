"""Modelli trasversali di Timone."""

from django.conf import settings
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models


class Manutenzione(models.Model):
    """Stato di manutenzione della piattaforma (una sola riga, pk=1).

    Lo cambiano `scripts/aggiorna.sh` e `manage.py manutenzione`. Quando è attiva Timone risponde
    503, tranne `/healthz/`, i file statici e il superutente di emergenza.
    """

    attiva = models.BooleanField(default=False)
    messaggio = models.CharField(max_length=300, blank=True)
    aggiornata_il = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "manutenzione"
        verbose_name_plural = "manutenzione"
        constraints = (
            models.CheckConstraint(condition=models.Q(pk=1), name="manutenzione_riga_unica"),
        )

    def __str__(self) -> str:
        return "attiva" if self.attiva else "disattiva"

    @classmethod
    def corrente(cls) -> Manutenzione:
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class Storico(models.Model):
    """Chi ha fatto cosa e quando (A-09). Si scrive solo con `timone.core.storico.registra`.

    Nei `dettagli` mai IBAN, chiavi o token. `utente_reale` è chi agiva impersonando `utente`.
    """

    quando = models.DateTimeField(auto_now_add=True, db_index=True)
    utente = models.ForeignKey(
        settings.AUTH_USER_MODEL, models.SET_NULL, null=True, blank=True, related_name="+"
    )
    utente_reale = models.ForeignKey(
        settings.AUTH_USER_MODEL, models.SET_NULL, null=True, blank=True, related_name="+"
    )
    azione = models.CharField(max_length=60)
    descrizione = models.TextField(blank=True)
    dettagli = models.JSONField(default=dict, blank=True)
    tipo_oggetto = models.ForeignKey(ContentType, models.PROTECT, null=True, blank=True)
    id_oggetto = models.CharField(max_length=40, blank=True)
    oggetto = GenericForeignKey("tipo_oggetto", "id_oggetto")

    class Meta:
        verbose_name = "voce dello storico"
        verbose_name_plural = "storico"
        ordering = ("-quando", "-pk")
        indexes = (models.Index(fields=("tipo_oggetto", "id_oggetto"), name="storico_oggetto"),)

    def __str__(self) -> str:
        return self.azione


class Impostazioni(models.Model):
    """Impostazioni della piattaforma (una sola riga, pk=1). Quelle dei moduli stanno nei moduli."""

    email_segreteria = models.EmailField(
        "email della segreteria",
        blank=True,
        help_text="Indirizzo a cui scrivere per chiedere aiuto: compare nelle email e nelle pagine.",
    )
    richieste_accesso_aperte = models.BooleanField(
        "richieste di accesso aperte",
        default=True,
        help_text="Se togli la spunta la pagina pubblica per chiedere l'accesso non accetta richieste.",
    )

    class Meta:
        verbose_name = "impostazioni"
        verbose_name_plural = "impostazioni"
        constraints = (
            models.CheckConstraint(condition=models.Q(pk=1), name="impostazioni_riga_unica"),
        )

    def __str__(self) -> str:
        return "Impostazioni della piattaforma"

    @classmethod
    def corrente(cls) -> Impostazioni:
        # Senza riga valgono i valori iniziali: nessuna scrittura durante una lettura
        return cls.objects.filter(pk=1).first() or cls(pk=1)


class Configurazione(models.Model):
    """Invio delle email e servizi collegati (una sola riga, pk=1).

    Si legge e si scrive solo con `timone.core.configurazione`. I campi `…_cifrato` contengono
    segreti: nessuna pagina li mostra e nello storico va solo il nome del campo.
    """

    class ModoEmail(models.TextChoices):
        SPENTO = "", "Spento"
        GOOGLE = "GOOGLE", "Google Workspace"
        SMTP = "SMTP", "Server SMTP"
        MAILPIT = "MAILPIT", "Mailpit (prova)"

    class Sicurezza(models.TextChoices):
        STARTTLS = "STARTTLS", "STARTTLS (di solito porta 587)"
        SSL = "SSL", "SSL/TLS (di solito porta 465)"
        NESSUNA = "NESSUNA", "Nessuna: messaggi e password viaggiano in chiaro"

    email_modo = models.CharField(
        "modo di invio", max_length=10, choices=ModoEmail, blank=True, default=ModoEmail.SPENTO
    )
    mittente_nome = models.CharField(
        "nome del mittente",
        max_length=80,
        blank=True,
        default="Timone",
        help_text="Chi riceve le email lo legge accanto all'indirizzo.",
    )
    gmail_casella = models.EmailField(
        "casella mittente",
        blank=True,
        help_text="Una casella vera del dominio, non un gruppo: le email partono da qui.",
    )
    gmail_account = models.EmailField(blank=True, editable=False)
    gmail_chiave_cifrato = models.TextField(blank=True, editable=False)
    smtp_server = models.CharField(
        "server", max_length=253, blank=True, help_text="Per esempio smtp.example.org."
    )
    smtp_porta = models.PositiveIntegerField(
        "porta", default=587, validators=[MinValueValidator(1), MaxValueValidator(65535)]
    )
    smtp_sicurezza = models.CharField(
        "sicurezza", max_length=10, choices=Sicurezza, default=Sicurezza.STARTTLS
    )
    smtp_utente = models.CharField(
        "utente", max_length=254, blank=True, help_text="Vuoto se il server non chiede l'accesso."
    )
    smtp_password_cifrato = models.TextField(blank=True, editable=False)
    smtp_ehlo = models.CharField(
        "nome con cui Timone si presenta al server",
        max_length=253,
        blank=True,
        help_text="Serve solo ad alcuni server (EHLO). Per esempio il dominio di Timone.",
    )
    smtp_mittente = models.EmailField("indirizzo del mittente", blank=True)

    gruppi_dominio = models.CharField(
        "dominio delle mailing list", max_length=253, default="agescicampania.net"
    )
    gruppi_proprietario = models.EmailField(
        "casella proprietaria",
        blank=True,
        help_text="La casella della segreteria, sullo stesso dominio, proprietaria di ogni lista.",
    )
    gruppi_account = models.EmailField(blank=True, editable=False)
    gruppi_chiave_cifrato = models.TextField(blank=True, editable=False)

    drive_condiviso_id = models.CharField(
        "identificativo del Drive condiviso",
        max_length=100,
        blank=True,
        help_text="L'ultima parte del suo indirizzo, dopo /folders/.",
    )
    drive_account = models.EmailField(blank=True, editable=False)
    drive_chiave_cifrato = models.TextField(blank=True, editable=False)

    distanze_chiave_cifrato = models.TextField(blank=True, editable=False)
    onesignal_segreto_cifrato = models.TextField(blank=True, editable=False)
    inviti_token_cifrato = models.TextField(blank=True, editable=False)
    errori_destinatari = models.TextField(
        "indirizzi",
        blank=True,
        help_text="Uno per riga. Vuoto: nessuna email, gli errori restano solo nel log del server.",
    )

    class Meta:
        verbose_name = "configurazione"
        verbose_name_plural = "configurazione"
        constraints = (
            models.CheckConstraint(condition=models.Q(pk=1), name="configurazione_riga_unica"),
        )

    def __str__(self) -> str:
        return "Email e collegamenti"


class TestoEmail(models.Model):
    """Testo di un'email cambiato dalla segreteria (D-75). Senza riga vale l'originale del codice."""

    codice = models.CharField(max_length=60, unique=True)
    oggetto = models.CharField(max_length=150)
    corpo = models.TextField()
    aggiornato_il = models.DateTimeField(auto_now=True)
    aggiornato_da = models.ForeignKey(
        settings.AUTH_USER_MODEL, models.SET_NULL, null=True, related_name="+"
    )

    class Meta:
        verbose_name = "testo di email"
        verbose_name_plural = "testi delle email"

    def __str__(self) -> str:
        return self.codice


class IscrizionePush(models.Model):
    """Un browser che riceve le notifiche push. Si elimina quando il servizio push la dà scaduta."""

    utente = models.ForeignKey(
        settings.AUTH_USER_MODEL, models.CASCADE, related_name="iscrizioni_push"
    )
    endpoint = models.URLField(max_length=1000, unique=True)
    p256dh = models.CharField(max_length=120)
    auth = models.CharField(max_length=60)
    dispositivo = models.CharField(max_length=60, blank=True)
    creata_il = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "iscrizione alle notifiche"
        verbose_name_plural = "iscrizioni alle notifiche"
        ordering = ("-creata_il",)

    def __str__(self) -> str:
        return self.dispositivo or "Dispositivo"


class MessaggioLetto(models.Model):
    """«Ho capito» su un messaggio di `da_sapere`: vale per la persona, su tutti i dispositivi."""

    utente = models.ForeignKey(
        settings.AUTH_USER_MODEL, models.CASCADE, related_name="messaggi_letti"
    )
    codice = models.CharField(max_length=60)
    letto_il = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "messaggio letto"
        verbose_name_plural = "messaggi letti"
        constraints = (
            models.UniqueConstraint(fields=("utente", "codice"), name="messaggio_letto_una_volta"),
        )

    def __str__(self) -> str:
        return self.codice


class VersioneInformativa(models.Model):
    """Informativa sulla privacy (D-75). Una versione pubblicata non si modifica più."""

    testo = models.TextField()
    creata_il = models.DateTimeField(auto_now_add=True)
    creata_da = models.ForeignKey(
        settings.AUTH_USER_MODEL, models.SET_NULL, null=True, blank=True, related_name="+"
    )
    pubblicata_il = models.DateTimeField(null=True, blank=True)
    pubblicata_da = models.ForeignKey(
        settings.AUTH_USER_MODEL, models.SET_NULL, null=True, blank=True, related_name="+"
    )

    class Meta:
        verbose_name = "versione dell'informativa"
        verbose_name_plural = "versioni dell'informativa"
        ordering = ("-pk",)

    def __str__(self) -> str:
        return f"Versione {self.pk}"


class ReleaseGitHub(models.Model):
    """Ultima release pubblicata su GitHub (una sola riga, pk=1)."""

    versione = models.CharField(max_length=40, blank=True)
    note = models.TextField(blank=True)
    pubblicata_il = models.DateTimeField(null=True, blank=True)
    url = models.URLField(max_length=500, blank=True)
    controllata_il = models.DateTimeField(null=True, blank=True)
    errore = models.CharField(max_length=200, blank=True)

    class Meta:
        verbose_name = "ultima release"
        verbose_name_plural = "ultima release"

    def __str__(self) -> str:
        return self.versione or "nessuna release"

    @classmethod
    def corrente(cls) -> ReleaseGitHub:
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class RichiestaAggiornamento(models.Model):
    """Aggiornamenti del server chiesti dal web (D-75)."""

    class Stato(models.TextChoices):
        IN_ATTESA = "IN_ATTESA", "In attesa"
        IN_CORSO = "IN_CORSO", "In corso"
        COMPLETATO = "COMPLETATO", "Completato"
        FALLITO = "FALLITO", "Non riuscito"
        ANNULLATO = "ANNULLATO", "Annullato"

    versione = models.CharField(max_length=40)
    versione_partenza = models.CharField(max_length=40, blank=True)
    richiesta_da = models.ForeignKey(
        settings.AUTH_USER_MODEL, models.SET_NULL, null=True, blank=True, related_name="+"
    )
    richiesta_il = models.DateTimeField(auto_now_add=True)
    stato = models.CharField(max_length=20, choices=Stato, default=Stato.IN_ATTESA)
    messaggio = models.CharField(max_length=500, blank=True)
    percentuale = models.PositiveSmallIntegerField(null=True, blank=True)
    log = models.TextField(blank=True)
    completato_il = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "richiesta di aggiornamento"
        verbose_name_plural = "richieste di aggiornamento"
        ordering = ("-richiesta_il",)
        constraints = (
            models.UniqueConstraint(
                fields=("stato",),
                condition=models.Q(stato="IN_ATTESA"),
                name="aggiornamento_una_richiesta_in_attesa",
            ),
        )

    def __str__(self) -> str:
        return f"{self.versione} ({self.get_stato_display()})"

    @property
    def aperta(self) -> bool:
        return self.stato in (self.Stato.IN_ATTESA, self.Stato.IN_CORSO)


class RegistroConservazione(models.Model):
    """Quanti dati ha tolto la conservazione automatica (A-08). Mai di chi."""

    quando = models.DateTimeField(auto_now_add=True, db_index=True)
    dati = models.CharField(max_length=120)
    quanti = models.PositiveIntegerField()

    class Meta:
        verbose_name = "voce del registro di conservazione"
        verbose_name_plural = "registro di conservazione"
        ordering = ("-quando", "-pk")

    def __str__(self) -> str:
        return f"{self.dati}: {self.quanti}"
