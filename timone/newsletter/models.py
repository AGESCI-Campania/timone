"""Newsletter (D-46…D-55, D-76). Si scrivono solo dai servizi.

`__str__` non contiene mai indirizzi o nomi di persone: può finire in un log.
"""

import uuid

from django.db import models
from django.db.models import Q
from django.utils import timezone

from timone.pubblici.models import Destinatari


class AppOneSignal(models.Model):
    """Un'app di OneSignal: solo capi oppure solo Rover e Scolte.

    Finché la segreteria non conferma l'allineamento iniziale Timone non vi scrive nulla (D-53).
    """

    nome = models.CharField(max_length=100, unique=True)
    app_id = models.UUIDField("identificativo dell'app", unique=True)
    chiave_cifrata = models.TextField(blank=True, editable=False)  # mai mostrata né registrata
    destinatari = models.CharField(max_length=4, choices=Destinatari)
    attiva = models.BooleanField(default=True)

    allineata_il = models.DateTimeField(null=True, blank=True)
    # Etichette di prima che la segreteria ha deciso di cancellare
    etichette_vecchie = models.JSONField(default=list, blank=True)
    # Segmenti che non sono di Timone ma occupano un posto
    altri_segmenti = models.PositiveSmallIntegerField(default=0)

    # Aggiornamenti
    in_attesa_dal = models.DateTimeField(null=True, blank=True)
    riprova_dal = models.DateTimeField(null=True, blank=True)
    ultimo_giro_il = models.DateTimeField(null=True, blank=True)  # inizio dell'ultimo riuscito
    controllata_il = models.DateField(null=True, blank=True)  # ultimo controllo della notte
    problema = models.CharField(max_length=300, blank=True)
    problema_statistiche = models.CharField(max_length=300, blank=True)
    da_confermare = models.BooleanField(default=False)  # fermo: decide la segreteria
    confermato = models.BooleanField(default=False)  # vale per un solo aggiornamento
    avvisata_il = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "app di OneSignal"
        verbose_name_plural = "app di OneSignal"
        ordering = ("nome",)

    def __str__(self) -> str:
        return self.nome

    @property
    def minori(self) -> bool:
        return self.destinatari == Destinatari.RS

    @property
    def pronta(self) -> bool:
        return self.attiva and bool(self.chiave_cifrata) and self.allineata_il is not None


class Iscritto(models.Model):
    """Un indirizzo di un'app. A OneSignal vanno solo email, `identificativo` ed etichette (D-49)."""

    class Stato(models.TextChoices):
        DA_CREARE = "DA_CREARE", "Da aggiungere"
        # Richiesta partita, risposta incerta: si riprova solo dopo aver riletto OneSignal
        INCERTO = "INCERTO", "In arrivo"
        PRESENTE = "PRESENTE", "Presente"
        DISISCRITTO = "DISISCRITTO", "Disiscritto"
        ASSENTE = "ASSENTE", "Tolto da OneSignal"  # da qualcuno, a mano: non si rimette
        RIFIUTATO = "RIFIUTATO", "Rifiutato da OneSignal"

    app = models.ForeignKey(AppOneSignal, models.PROTECT, related_name="iscritti")
    identificativo = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    email = models.EmailField()  # sempre minuscola
    stato = models.CharField(max_length=11, choices=Stato, default=Stato.DA_CREARE, db_index=True)
    # La persona di cui valgono i dati; se l'indirizzo è di più persone, quella scelta
    capo = models.ForeignKey(
        "anagrafica.Capo", models.SET_NULL, null=True, blank=True, related_name="+"
    )
    giovane = models.ForeignKey(
        "pubblici.SocioGiovane", models.SET_NULL, null=True, blank=True, related_name="+"
    )
    da_scegliere = models.BooleanField(default=False)  # più persone con dati diversi
    scelta_il = models.DateTimeField(null=True, blank=True)  # dalla segreteria
    etichette = models.JSONField(default=dict, blank=True)  # come devono essere
    etichette_inviate = models.JSONField(default=dict, blank=True)  # come sono su OneSignal
    tentato_il = models.DateTimeField(null=True, blank=True)
    presente_dal = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "iscritto"
        verbose_name_plural = "iscritti"
        ordering = ("pk",)
        constraints = (
            models.UniqueConstraint(fields=("app", "email"), name="newsletter_iscritto_unico"),
            models.CheckConstraint(
                condition=Q(capo__isnull=True) | Q(giovane__isnull=True),
                name="newsletter_iscritto_capo_o_giovane",
            ),
        )

    def __str__(self) -> str:
        return f"Iscritto {self.pk}"


class Escluso(models.Model):
    """Chi si è disiscritto: in quell'app non torna mai, nemmeno se cambia indirizzo o ricompare in
    un import. Nell'app dell'altro pubblico può entrare, se non vale per tutte.

    Dell'indirizzo resta solo un'impronta; il legame con la persona sparisce con i suoi dati (D-76).
    """

    class Fonte(models.TextChoices):
        AVVISO = "AVVISO", "Avviso di OneSignal"
        CONTROLLO = "CONTROLLO", "Controllo della notte"
        ALLINEAMENTO = "ALLINEAMENTO", "Allineamento iniziale"
        INVIO = "INVIO", "Statistiche di un invio"

    app = models.ForeignKey(AppOneSignal, models.PROTECT, related_name="esclusi")
    impronta = models.CharField(max_length=64, db_index=True)
    capo = models.ForeignKey(
        "anagrafica.Capo", models.SET_NULL, null=True, blank=True, related_name="+"
    )
    giovane = models.ForeignKey(
        "pubblici.SocioGiovane", models.SET_NULL, null=True, blank=True, related_name="+"
    )
    fonte = models.CharField(max_length=12, choices=Fonte)
    # Era nell'app sbagliata: ciò che ha rifiutato è la newsletter dell'altra
    vale_per_tutte = models.BooleanField(default=False)
    escluso_il = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "disiscritto"
        verbose_name_plural = "disiscritti"
        ordering = ("-escluso_il", "-pk")

    def __str__(self) -> str:
        return f"Disiscritto {self.pk}"


class Rimozione(models.Model):
    """Coda di chi va tolto da OneSignal: solo identificativi, mai indirizzi.

    Fatta, la riga resta qualche giorno: l'elenco di OneSignal può mostrare ancora la persona.
    """

    class Alias(models.TextChoices):
        NOSTRO = "external_id", "Identificativo di Timone"
        ONESIGNAL = "onesignal_id", "Identificativo di OneSignal"

    app = models.ForeignKey(AppOneSignal, models.PROTECT, related_name="rimozioni")
    alias = models.CharField(max_length=12, choices=Alias)
    valore = models.CharField(max_length=128)
    # Spostamento: si toglie solo quando nell'app giusta la persona c'è, o risulta disiscritta
    impronta = models.CharField(max_length=64, blank=True)
    destinazione = models.CharField(max_length=4, choices=Destinatari, blank=True)
    creata_il = models.DateTimeField(default=timezone.now)
    fatta_il = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "persona da togliere"
        verbose_name_plural = "persone da togliere"
        ordering = ("pk",)
        constraints = (
            models.UniqueConstraint(
                fields=("app", "alias", "valore"), name="newsletter_rimozione_unica"
            ),
        )

    def __str__(self) -> str:
        return f"Rimozione {self.pk}"


class Allineamento(models.Model):
    """L'elenco letto da OneSignal prima di cominciare, da confermare (D-53).

    `righe` contiene indirizzi: si svuota alla fine, o dopo una settimana.
    """

    class Stato(models.TextChoices):
        RICHIESTO = "RICHIESTO", "In preparazione"
        PRONTO = "PRONTO", "Da confermare"
        CONFERMATO = "CONFERMATO", "Confermato"
        ANNULLATO = "ANNULLATO", "Annullato"

    app = models.ForeignKey(AppOneSignal, models.PROTECT, related_name="allineamenti")
    stato = models.CharField(max_length=10, choices=Stato, default=Stato.RICHIESTO)
    richiesto_da = models.ForeignKey("accounts.User", models.SET_NULL, null=True, related_name="+")
    richiesto_il = models.DateTimeField(auto_now_add=True)
    pronto_il = models.DateTimeField(null=True, blank=True)
    concluso_il = models.DateTimeField(null=True, blank=True)
    # [{"onesignal_id", "email", "tipo"}] di chi va spostato o non è in anagrafica
    righe = models.JSONField(default=list, blank=True)
    etichette = models.JSONField(default=dict, blank=True)  # etichetta di prima -> quante persone
    riepilogo = models.JSONField(default=dict, blank=True)  # solo numeri

    class Meta:
        verbose_name = "allineamento"
        verbose_name_plural = "allineamenti"
        ordering = ("-pk",)
        constraints = (
            models.UniqueConstraint(
                fields=("app",),
                condition=Q(stato__in=("RICHIESTO", "PRONTO")),
                name="newsletter_allineamento_uno_alla_volta",
            ),
            models.CheckConstraint(
                condition=Q(stato="PRONTO") | Q(righe=[]),
                name="newsletter_allineamento_righe_svuotate",
            ),
        )

    def __str__(self) -> str:
        return f"Allineamento {self.pk}"


class Segmento(models.Model):
    """Un pubblico pubblicato in un'app (D-51)."""

    class Stato(models.TextChoices):
        DA_PUBBLICARE = "DA_PUBBLICARE", "In pubblicazione"
        PUBBLICATO = "PUBBLICATO", "Pubblicato"
        DA_RITIRARE = "DA_RITIRARE", "In ritiro"

    app = models.ForeignKey(AppOneSignal, models.PROTECT, related_name="segmenti")
    pubblico = models.ForeignKey("pubblici.Pubblico", models.PROTECT, related_name="segmenti")
    stato = models.CharField(max_length=13, choices=Stato, default=Stato.DA_PUBBLICARE)
    onesignal_id = models.CharField(max_length=64, blank=True)
    # Va nella descrizione: se la risposta si perde, Timone riconosce il segmento come suo
    segno = models.UUIDField(default=uuid.uuid4, editable=False)
    nome_inviato = models.CharField(max_length=128, blank=True)
    filtri_inviati = models.JSONField(default=list, blank=True)
    problema = models.CharField(max_length=300, blank=True)
    tentato_il = models.DateTimeField(null=True, blank=True)
    pubblicato_da = models.ForeignKey("accounts.User", models.SET_NULL, null=True, related_name="+")
    pubblicato_il = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "segmento"
        verbose_name_plural = "segmenti"
        ordering = ("pubblico__nome",)
        constraints = (
            models.UniqueConstraint(fields=("app", "pubblico"), name="newsletter_segmento_unico"),
        )

    def __str__(self) -> str:
        return f"Segmento {self.pk}"


class Invio(models.Model):
    """Una newsletter inviata da OneSignal, con i suoi totali."""

    class Dettaglio(models.TextChoices):
        IN_ATTESA = "IN_ATTESA", "Dopo 7 giorni dall'invio"
        LETTO = "LETTO", "Disponibile"
        NON_LEGGIBILE = "NON_LEGGIBILE", "Il file di OneSignal non si legge"
        NON_DISPONIBILE = "NON_DISPONIBILE", "Non disponibile"

    app = models.ForeignKey(AppOneSignal, models.PROTECT, related_name="invii")
    messaggio_id = models.CharField(max_length=64)
    nome = models.CharField(max_length=200)
    inviato_il = models.DateTimeField(db_index=True)
    segmenti = models.JSONField(default=list, blank=True)  # nomi o identificativi, come arrivano
    # Vuoti quando OneSignal non li dà
    inviati = models.PositiveIntegerField(null=True, blank=True)
    consegnati = models.PositiveIntegerField(null=True, blank=True)
    aperture = models.PositiveIntegerField(null=True, blank=True)  # persone, non volte
    clic = models.PositiveIntegerField(null=True, blank=True)
    disiscritti = models.PositiveIntegerField(null=True, blank=True)
    rimbalzati = models.PositiveIntegerField(null=True, blank=True)
    dettaglio = models.CharField(max_length=15, choices=Dettaglio, default=Dettaglio.IN_ATTESA)

    class Meta:
        verbose_name = "invio"
        verbose_name_plural = "invii"
        ordering = ("-inviato_il", "-pk")
        constraints = (
            models.UniqueConstraint(fields=("app", "messaggio_id"), name="newsletter_invio_unico"),
        )

    def __str__(self) -> str:
        return f"Invio {self.pk}"


class TotaleInvio(models.Model):
    """Totali di un invio per zona (`gruppo` vuoto) o per gruppo. Restano sempre.

    Per Rover e Scolte le righe sotto i 5 iscritti non si salvano nemmeno (D-76).
    """

    invio = models.ForeignKey(Invio, models.CASCADE, related_name="totali")
    zona = models.CharField(max_length=100, blank=True)
    gruppo = models.CharField(max_length=100, blank=True)
    iscritti = models.PositiveIntegerField()
    consegnati = models.PositiveIntegerField(null=True, blank=True)
    aperture = models.PositiveIntegerField(null=True, blank=True)
    clic = models.PositiveIntegerField(null=True, blank=True)
    disiscritti = models.PositiveIntegerField(null=True, blank=True)

    class Meta:
        verbose_name = "totale di un invio"
        verbose_name_plural = "totali degli invii"
        ordering = ("zona", "gruppo")
        constraints = (
            models.UniqueConstraint(
                fields=("invio", "zona", "gruppo"), name="newsletter_totale_unico"
            ),
        )

    def __str__(self) -> str:
        return f"Totale {self.pk}"


class EsitoCapo(models.Model):
    """Che cosa ha fatto un capo con un invio: 24 mesi, solo segreteria e amministratore (D-54).

    Punta solo a `Capo`: per Rover e Scolte non c'è dove salvarlo. Nessun vincolo di unicità:
    impedirebbe di collegare due codici della stessa persona (D-68).
    """

    invio = models.ForeignKey(Invio, models.CASCADE, related_name="esiti")
    capo = models.ForeignKey("anagrafica.Capo", models.CASCADE, related_name="+")
    # Vuoto se il file di OneSignal non lo dice
    consegnato = models.BooleanField(null=True)
    aperto = models.BooleanField(null=True)
    cliccato = models.BooleanField(null=True)

    class Meta:
        verbose_name = "esito per capo"
        verbose_name_plural = "esiti per capo"
        ordering = ("pk",)

    def __str__(self) -> str:
        return f"Esito {self.pk}"
