"""Modelli trasversali di Timone."""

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
