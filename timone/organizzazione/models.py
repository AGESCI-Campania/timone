"""Zone e gruppi della Regione (D-13)."""

import re
import unicodedata

from django.db import models


def normalizza(nome: str) -> str:
    """Per il confronto dei nomi: maiuscolo, senza accenti e spazi doppi. Mai per somiglianza."""
    senza_accenti = unicodedata.normalize("NFKD", nome).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", senza_accenti).strip().upper()


class Zona(models.Model):
    nome = models.CharField(max_length=100, unique=True)
    attiva = models.BooleanField(default=True)

    class Meta:
        verbose_name = "zona"
        verbose_name_plural = "zone"
        ordering = ("nome",)

    def __str__(self) -> str:
        return self.nome


class AliasZona(models.Model):
    """Nome con cui BuonaStrada indica la zona. `nome` è già normalizzato."""

    zona = models.ForeignKey(Zona, models.CASCADE, related_name="alias")
    nome = models.CharField(max_length=100, unique=True)

    class Meta:
        verbose_name = "nome equivalente di zona"
        verbose_name_plural = "nomi equivalenti di zona"
        ordering = ("nome",)

    def __str__(self) -> str:
        return self.nome

    def save(self, *args, **kwargs) -> None:
        self.nome = normalizza(self.nome)
        super().save(*args, **kwargs)


class Gruppo(models.Model):
    """Si riconosce dall'ordinale, anche se cambia nome."""

    class Tipo(models.TextChoices):
        GRUPPO = "GRUPPO", "Gruppo"
        COMITATO_ZONA = "COMITATO_ZONA", "Comitato di zona"
        COMITATO_REGIONALE = "COMITATO_REGIONALE", "Comitato regionale"

    ordinale = models.CharField(max_length=10, unique=True)
    nome = models.CharField(max_length=100)
    tipo = models.CharField(max_length=20, choices=Tipo, default=Tipo.GRUPPO)
    zona = models.ForeignKey(
        Zona, models.PROTECT, related_name="gruppi", null=True, blank=True
    )  # vuota solo per il comitato regionale
    attivo = models.BooleanField(default=True)

    class Meta:
        verbose_name = "gruppo"
        verbose_name_plural = "gruppi"
        ordering = ("nome",)
        constraints = (
            models.CheckConstraint(
                condition=models.Q(zona__isnull=False) | models.Q(tipo="COMITATO_REGIONALE"),
                name="gruppo_con_zona",
                violation_error_message="Indica la zona del gruppo.",
            ),
        )

    def __str__(self) -> str:
        return self.nome

    @staticmethod
    def tipo_dal_nome(nome: str) -> Gruppo.Tipo:
        nome = normalizza(nome)
        if nome.startswith("COM REG "):
            return Gruppo.Tipo.COMITATO_REGIONALE
        if nome.startswith("COM ZONA "):
            return Gruppo.Tipo.COMITATO_ZONA
        return Gruppo.Tipo.GRUPPO
