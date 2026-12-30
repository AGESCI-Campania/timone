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


class RuoloQuerySet(models.QuerySet["Ruolo"]):
    def attivi(self, giorno: datetime.date | None = None) -> RuoloQuerySet:
        giorno = giorno or timezone.localdate()
        return self.filter(dal__lte=giorno).filter(
            models.Q(al__isnull=True) | models.Q(al__gte=giorno)
        )


class Ruolo(models.Model):
    """Ruoli con date di inizio e fine (D-07): si chiudono, non si cancellano.

    Capocampo e delegato stanno nel modulo dei bilanci, legati all'evento.
    """

    class Tipo(models.TextChoices):
        ADMIN = "ADMIN", "Amministratore"
        SEGRETERIA = "SEGRETERIA", "Segreteria"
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
    al = models.DateField(null=True, blank=True)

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
                condition=models.Q(tipo__in=("ADMIN", "SEGRETERIA"), origine="SESTANTE")
                | (~models.Q(tipo__in=("ADMIN", "SEGRETERIA")) & ~models.Q(origine="SESTANTE")),
                name="ruolo_globale_solo_da_sestante",
            ),
        )

    def __str__(self) -> str:
        return self.get_tipo_display()
