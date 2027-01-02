"""Utente di Timone, identificato dall'email (D-05).

AUTH_USER_MODEL = "accounts.User": non si cambia dopo la prima migrazione.
"""

import datetime
from typing import Any, ClassVar

from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.db import models
from django.db.models.functions import Lower
from django.utils import timezone


class UserManager(BaseUserManager["User"]):
    use_in_migrations = True

    @classmethod
    def normalize_email(cls, email: str | None) -> str:
        # Minuscolo anche prima della chiocciola: il collegamento con Sestante non distingue
        return (email or "").strip().lower()

    def get_by_natural_key(self, username: str | None) -> User:
        return self.get(email__iexact=username)

    def _crea(self, email: str, password: str | None, **extra: Any) -> User:
        if not email:
            raise ValueError("L'email è obbligatoria.")
        utente = self.model(email=self.normalize_email(email), **extra)
        utente.set_password(password)  # None = password inutilizzabile
        utente.save(using=self._db)
        return utente

    def create_user(self, email: str, password: str | None = None, **extra: Any) -> User:
        return self._crea(email, password, **{**extra, "is_staff": False, "is_superuser": False})

    def create_superuser(self, email: str, password: str | None = None, **extra: Any) -> User:
        """Il superutente di emergenza: il database ne ammette uno solo."""
        return self._crea(email, password, **{**extra, "is_staff": True, "is_superuser": True})


class User(AbstractUser):
    username = None  # type: ignore[assignment]
    email = models.EmailField("email", unique=True)
    # D-05: un capo ha al massimo un account. Lo sposta solo la segreteria, con storico
    capo = models.OneToOneField(
        "anagrafica.Capo", models.PROTECT, null=True, blank=True, related_name="utente"
    )

    # D-67: vuota = si usa l'email di accesso. La nuova vale solo dopo la conferma dal link
    email_avvisi = models.EmailField("email per gli avvisi", blank=True)
    email_avvisi_in_attesa = models.EmailField(blank=True, editable=False)
    push_attive = models.BooleanField("notifiche push", default=True)
    # Qui e non nel browser: sul dispositivo non si salva niente (D-15)
    suggerimento_app_nascosto = models.BooleanField(default=False, editable=False)
    # Immagine arrivata da Sestante, già ridotta e ricodificata; l'impronta è dell'originale
    foto = models.FileField(upload_to="foto/", blank=True)
    foto_impronta = models.CharField(max_length=64, blank=True, editable=False)
    # Ultimo accesso con Sestante, cioè ultima lettura dei gruppi (D-82)
    gruppi_letti_il = models.DateTimeField(null=True, blank=True, editable=False)

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS: ClassVar[list[str]] = []

    objects: ClassVar[UserManager] = UserManager()  # type: ignore[assignment]

    class Meta:
        verbose_name = "utente"
        verbose_name_plural = "utenti"
        constraints = (
            models.UniqueConstraint(
                Lower("email"),
                name="utente_email_unica_senza_maiuscole",
                violation_error_message="Esiste già un utente con questa email.",
            ),
            models.UniqueConstraint(
                fields=("is_superuser",),
                condition=models.Q(is_superuser=True),
                name="utente_un_solo_superutente",
                violation_error_message="Esiste già il superutente di emergenza.",
            ),
        )

    def __str__(self) -> str:
        return self.email

    @property
    def nome_visibile(self) -> str:
        """Nome del capo, altrimenti quello di Sestante, altrimenti l'email."""
        if self.capo:
            return self.capo.nome_completo
        return self.get_full_name() or self.email

    @property
    def indirizzo_avvisi(self) -> str:
        return self.email_avvisi or self.email


# Senza una nuova lettura dei gruppi un ruolo globale è sospeso, anche per le email (D-82)
SOSPENSIONE = datetime.timedelta(days=30)


class RuoloQuerySet(models.QuerySet["Ruolo"]):
    def attivi(self, giorno: datetime.date | None = None) -> RuoloQuerySet:
        """Quelli che danno permessi ed email. Nelle pagine i ruoli globali hanno un limite in più,
        che dipende dalla sessione: lo applica `permessi.ruoli`."""
        return self.anche_sospesi(giorno).filter(
            ~models.Q(origine="SESTANTE")
            | models.Q(utente__gruppi_letti_il__gt=timezone.now() - SOSPENSIONE)
        )

    def anche_sospesi(self, giorno: datetime.date | None = None) -> RuoloQuerySet:
        """Non chiusi e nel periodo, compresi i ruoli globali sospesi: per proteggere l'account e per
        mostrarli, mai per dare permessi. Una delega vale solo finché vale il ruolo di chi delega,
        anche prima che il lavoro notturno la chiuda."""
        giorno = giorno or timezone.localdate()

        def vale(prefisso: str = "") -> models.Q:
            return models.Q(
                **{f"{prefisso}chiuso_il__isnull": True, f"{prefisso}dal__lte": giorno}
            ) & (
                models.Q(**{f"{prefisso}al__isnull": True})
                | models.Q(**{f"{prefisso}al__gte": giorno})
            )

        return self.filter(vale()).filter(
            models.Q(delegato_da__isnull=True) | vale("delegato_da__")
        )


class Ruolo(models.Model):
    """Ruoli con date di inizio e fine (D-07): si chiudono, non si cancellano.

    Capocampo e delegato stanno nel modulo dei bilanci, legati all'evento.
    """

    class Tipo(models.TextChoices):
        ADMIN = "ADMIN", "Amministratore"
        SEGRETERIA = "SEGRETERIA", "Segreteria"
        TECNICO = "TECNICO", "Amministratore tecnico"
        IRO = "IRO", "Incaricato regionale all'Organizzazione"
        RR = "RR", "Responsabile regionale"
        INCARICATO_CDC = "INCARICATO_CDC", "Incaricato di un centro di costo"
        REDAZIONE_NEWSLETTER = "REDAZIONE_NEWSLETTER", "Redazione della newsletter"

    class Origine(models.TextChoices):
        SESTANTE = "SESTANTE", "Sestante"  # globali: ricalcolati a ogni accesso
        INCARICO = "INCARICO", "Incarico regionale"
        SEGRETERIA = "SEGRETERIA", "Assegnato dalla segreteria"
        DELEGA = "DELEGA", "Delega"

    utente = models.ForeignKey(User, models.CASCADE, related_name="ruoli")
    tipo = models.CharField(max_length=20, choices=Tipo)
    origine = models.CharField(max_length=10, choices=Origine)
    centro = models.ForeignKey(
        "centri.CentroDiCosto", models.PROTECT, null=True, blank=True, related_name="ruoli"
    )
    incarico = models.ForeignKey(
        "anagrafica.Incarico", models.PROTECT, null=True, blank=True, related_name="ruoli"
    )
    # Per le deleghe: il ruolo di chi delega. Se finisce quello, finisce la delega
    delegato_da = models.ForeignKey(
        "self", models.PROTECT, null=True, blank=True, related_name="deleghe"
    )
    dal = models.DateField(default=timezone.localdate)
    al = models.DateField(null=True, blank=True)  # ultimo giorno compreso
    # Revoca con effetto immediato: `al` da solo varrebbe fino a sera
    chiuso_il = models.DateTimeField(null=True, blank=True, editable=False)

    objects = RuoloQuerySet.as_manager()

    class Meta:
        verbose_name = "ruolo"
        verbose_name_plural = "ruoli"
        ordering = ("utente", "tipo", "-dal")
        constraints = (
            models.CheckConstraint(
                condition=models.Q(tipo="INCARICATO_CDC", centro__isnull=False)
                | (~models.Q(tipo="INCARICATO_CDC") & models.Q(centro__isnull=True)),
                name="ruolo_centro_solo_per_incaricati",
            ),
            # Timone non assegna mai i ruoli globali (D-07)
            models.CheckConstraint(
                condition=models.Q(tipo__in=("ADMIN", "SEGRETERIA", "TECNICO"), origine="SESTANTE")
                | (
                    ~models.Q(tipo__in=("ADMIN", "SEGRETERIA", "TECNICO"))
                    & ~models.Q(origine="SESTANTE")
                ),
                name="ruolo_globale_solo_da_sestante",
            ),
            models.CheckConstraint(
                condition=models.Q(origine="DELEGA", delegato_da__isnull=False, al__isnull=False)
                | (~models.Q(origine="DELEGA") & models.Q(delegato_da__isnull=True)),
                name="ruolo_delega_a_tempo",
            ),
        )

    def __str__(self) -> str:
        return self.get_tipo_display()

    @property
    def sospeso(self) -> bool:
        """Ruolo globale con i gruppi non riletti da troppo tempo: torna al prossimo accesso."""
        letti = self.utente.gruppi_letti_il
        return self.origine == self.Origine.SESTANTE and (
            letti is None or letti <= timezone.now() - SOSPENSIONE
        )


class InvitoSestante(models.Model):
    """Invito a creare l'account su Sestante (contratto SSO § 10), uno per utente.

    `token` è la chiave dell'invito e finisce nel link: mai nei log, nello storico o nelle pagine.
    """

    class Stato(models.TextChoices):
        DA_INVIARE = "DA_INVIARE", "In partenza"
        IN_CORSO = "IN_CORSO", "Invio non completato"
        INVIATO = "INVIATO", "Inviato"
        ERRORE = "ERRORE", "Non partito"
        SENZA_TOKEN = "SENZA_TOKEN", "Inviti non configurati"
        REVOCATO = "REVOCATO", "Revocato"
        USATO = "USATO", "Accettato"

    class Motivo(models.TextChoices):
        ACCESSO = "ACCESSO", "Accesso a Timone"
        RUOLO = "RUOLO", "Ruolo assegnato"  # si revoca se il ruolo viene tolto prima dell'accesso

    utente = models.OneToOneField(User, models.CASCADE, related_name="invito")
    stato = models.CharField(max_length=12, choices=Stato, default=Stato.DA_INVIARE)
    motivo = models.CharField(max_length=10, choices=Motivo, default=Motivo.ACCESSO)
    token = models.CharField(max_length=64, blank=True, editable=False)
    richiesto_da = models.ForeignKey(User, models.SET_NULL, null=True, related_name="+")
    creato_il = models.DateTimeField(auto_now_add=True)
    scade_il = models.DateTimeField(null=True, blank=True)
    inviato_il = models.DateTimeField(null=True, blank=True)
    errore = models.CharField(max_length=200, blank=True)

    class Meta:
        verbose_name = "invito su Sestante"
        verbose_name_plural = "inviti su Sestante"

    def __str__(self) -> str:
        return self.get_stato_display()

    @property
    def scaduto(self) -> bool:
        return self.scade_il is not None and self.scade_il <= timezone.now()

    @property
    def da_sistemare(self) -> bool:
        return self.stato in ("IN_CORSO", "ERRORE", "SENZA_TOKEN") or (
            self.stato == "INVIATO" and self.scaduto
        )


class RichiestaAccesso(models.Model):
    """Coda della segreteria (D-65, D-66, D-42).

    Le richieste dalla pagina pubblica nascono RICEVUTA senza nessun controllo, così la risposta è
    la stessa per tutti; il confronto con l'anagrafica avviene dopo, e quelle che non corrispondono
    si eliminano.
    """

    class Tipo(models.TextChoices):
        ACCESSO = "ACCESSO", "Richiesta di accesso"
        COLLEGAMENTO = "COLLEGAMENTO", "Collegamento al codice socio"
        DELEGA = "DELEGA", "Email da sistemare per una delega"

    class Stato(models.TextChoices):
        RICEVUTA = "RICEVUTA", "Da controllare"
        APERTA = "APERTA", "In attesa"
        APPROVATA = "APPROVATA", "Approvata"
        RIFIUTATA = "RIFIUTATA", "Rifiutata"
        ANNULLATA = "ANNULLATA", "Annullata"

    tipo = models.CharField(max_length=12, choices=Tipo)
    stato = models.CharField(max_length=10, choices=Stato, default=Stato.APERTA, db_index=True)
    codice_socio = models.CharField(max_length=12, blank=True)
    email_dichiarata = models.EmailField(blank=True)  # quella che la persona dà per BuonaStrada
    email_accesso = models.EmailField(blank=True)
    capo = models.ForeignKey(
        "anagrafica.Capo", models.CASCADE, null=True, blank=True, related_name="richieste_accesso"
    )
    utente = models.ForeignKey(
        User, models.CASCADE, null=True, blank=True, related_name="richieste_accesso"
    )
    richiesto_da = models.ForeignKey(User, models.SET_NULL, null=True, blank=True, related_name="+")
    ricevuta_il = models.DateTimeField(auto_now_add=True)
    decisa_il = models.DateTimeField(null=True, blank=True)
    decisa_da = models.ForeignKey(User, models.SET_NULL, null=True, blank=True, related_name="+")
    motivo = models.CharField(max_length=300, blank=True)

    class Meta:
        verbose_name = "richiesta di accesso"
        verbose_name_plural = "richieste di accesso"
        ordering = ("ricevuta_il", "pk")

    def __str__(self) -> str:
        return f"{self.get_tipo_display()} ({self.get_stato_display()})"
