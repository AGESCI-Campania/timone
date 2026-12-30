"""Centri di costo (D-24). Budget e calcoli arrivano con F4."""

from django.db import models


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
