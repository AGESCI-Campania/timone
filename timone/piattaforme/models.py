"""Stato delle piattaforme (D-81). Le versioni installate non si salvano: si leggono dal file del server."""

from django.conf import settings
from django.db import models


class Controllo(models.Model):
    """Ultime versioni pubblicate e avvisi già mandati (una sola riga, pk=1)."""

    fonti = models.JSONField(default=dict, blank=True)  # {fonte: {"dati": …, "letta_il": ISO}}
    errori = models.JSONField(default=list, blank=True)
    controllato_il = models.DateTimeField(null=True, blank=True)
    riepilogo_del = models.DateField(null=True, blank=True)
    segnalate = models.JSONField(default=list, blank=True)
    backup_segnalati = models.JSONField(default=dict, blank=True)

    class Meta:
        verbose_name = "controllo delle versioni"
        verbose_name_plural = "controllo delle versioni"
        constraints = (
            models.CheckConstraint(
                condition=models.Q(pk=1), name="controllo_piattaforme_riga_unica"
            ),
        )

    def __str__(self) -> str:
        return "Controllo delle versioni"

    @classmethod
    def corrente(cls) -> Controllo:
        # Senza riga: nessuna scrittura durante una lettura
        return cls.objects.filter(pk=1).first() or cls(pk=1)


class _SuUnaVersione(models.Model):
    """Vale per una sola versione: quando ne esce un'altra la voce torna com'era."""

    piattaforma = models.CharField(max_length=20)
    voce = models.CharField(max_length=40)
    versione = models.CharField(max_length=60)
    utente = models.ForeignKey(settings.AUTH_USER_MODEL, models.SET_NULL, null=True)
    dal = models.DateTimeField(auto_now_add=True)
    chiuso_il = models.DateTimeField(null=True, blank=True, editable=False)

    class Meta:
        abstract = True


class Presa(_SuUnaVersione):
    """«Me ne occupo io»."""

    class Meta:
        verbose_name = "presa in carico"
        verbose_name_plural = "prese in carico"
        ordering = ("-dal",)
        constraints = (
            models.UniqueConstraint(
                fields=("piattaforma", "voce", "versione"),
                condition=models.Q(chiuso_il__isnull=True),
                name="presa_una_aperta_per_versione",
            ),
        )

    def __str__(self) -> str:
        return f"{self.piattaforma}: {self.voce} {self.versione}"


class Rinvio(_SuUnaVersione):
    """«Non importante», fino alla data in cui riparlarne."""

    motivo = models.CharField(max_length=300)
    riparlarne_il = models.DateField()

    class Meta:
        verbose_name = "rinvio"
        verbose_name_plural = "rinvii"
        ordering = ("-dal",)
        constraints = (
            models.UniqueConstraint(
                fields=("piattaforma", "voce", "versione"),
                condition=models.Q(chiuso_il__isnull=True),
                name="rinvio_uno_aperto_per_versione",
            ),
        )

    def __str__(self) -> str:
        return f"{self.piattaforma}: {self.voce} {self.versione}"


class SenzaAvvisi(models.Model):
    """Chi ha spento gli avvisi di questo modulo. Senza riga li riceve."""

    utente = models.OneToOneField(settings.AUTH_USER_MODEL, models.CASCADE, related_name="+")

    class Meta:
        verbose_name = "avvisi spenti"
        verbose_name_plural = "avvisi spenti"

    def __str__(self) -> str:
        return str(self.utente)
