"""Eventi: lo stesso oggetto per bilanci, note spese e liste E/G (D-41)."""

from django.db import models
from django.db.models import Q


class TipoEvento(models.Model):
    class Variante(models.TextChoices):
        METODO = "METODO", "Area Metodo"
        FOCA = "FOCA", "Formazione Capi"

    codice = models.SlugField(max_length=30, unique=True)
    nome = models.CharField(max_length=100, unique=True)
    variante = models.CharField(max_length=10, choices=Variante)
    attivo = models.BooleanField(default=True)
    ordine = models.PositiveSmallIntegerField(default=100)

    class Meta:
        verbose_name = "tipo di evento"
        verbose_name_plural = "tipi di evento"
        ordering = ("ordine", "nome")

    def __str__(self) -> str:
        return self.nome


class Evento(models.Model):
    titolo = models.CharField(max_length=200)
    codice_buonacaccia = models.CharField(max_length=20, unique=True, null=True, blank=True)
    tipo = models.ForeignKey(TipoEvento, models.PROTECT, null=True, blank=True)
    dal = models.DateField(null=True, blank=True)
    al = models.DateField(null=True, blank=True)
    localita = models.CharField("località", max_length=150, blank=True)
    centro = models.ForeignKey(
        "centri.CentroDiCosto", models.PROTECT, null=True, blank=True, related_name="eventi"
    )
    # Falso se l'ha creato un capo dalla nota spese, finché la segreteria non lo convalida (D-17)
    convalidato = models.BooleanField(default=True)
    unito_a = models.ForeignKey("self", models.PROTECT, null=True, blank=True, related_name="uniti")
    creato_da = models.ForeignKey(
        "accounts.User", models.SET_NULL, null=True, blank=True, related_name="+"
    )
    creato_il = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "evento"
        verbose_name_plural = "eventi"
        ordering = ("-dal", "titolo")
        constraints = (
            models.CheckConstraint(
                condition=Q(al__isnull=True) | Q(al__gte=models.F("dal")),
                name="evento_date",
                violation_error_message="La fine viene prima dell'inizio.",
            ),
        )

    def __str__(self) -> str:
        return self.titolo
