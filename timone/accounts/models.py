"""Utente di Timone, identificato dall'email (D-05).

AUTH_USER_MODEL = "accounts.User": non si cambia dopo la prima migrazione.
"""

from typing import Any, ClassVar

from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.db import models
from django.db.models.functions import Lower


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
