"""Centri di costo e budget per anno scout (D-24)."""

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q


class CentroDiCosto(models.Model):
    codice = models.CharField(max_length=20, unique=True)
    nome = models.CharField(max_length=120)
    padre = models.ForeignKey("self", models.PROTECT, null=True, blank=True, related_name="figli")
    attivo = models.BooleanField(default=True)

    class Meta:
        verbose_name = "centro di costo"
        verbose_name_plural = "centri di costo"
        ordering = ("codice",)

    def __str__(self) -> str:
        return self.nome

    def clean(self) -> None:
        nodo, passati = self.padre, {self.pk}
        while nodo is not None:
            if nodo.pk in passati:
                raise ValidationError({"padre": "Il centro finirebbe sotto sé stesso."})
            passati.add(nodo.pk)
            nodo = nodo.padre


class Budget(models.Model):
    """Importi in centesimi. Mai sommati tra padre e figli (D-24)."""

    centro = models.ForeignKey(CentroDiCosto, models.PROTECT, related_name="budget")
    anno = models.PositiveSmallIntegerField("anno scout")
    importo = models.BigIntegerField(null=True, blank=True)  # vuoto = budget non indicato
    speso_prima = models.BigIntegerField("già speso prima di Timone", default=0)

    class Meta:
        verbose_name = "budget"
        verbose_name_plural = "budget"
        ordering = ("-anno", "centro")
        constraints = (
            models.UniqueConstraint(fields=("centro", "anno"), name="budget_unico"),
            models.CheckConstraint(
                condition=(Q(importo__isnull=True) | Q(importo__gte=0)) & Q(speso_prima__gte=0),
                name="budget_non_negativo",
            ),
        )

    def __str__(self) -> str:
        return f"{self.centro} {self.anno}"
