"""Modelli trasversali di Timone."""

from django.conf import settings
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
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
