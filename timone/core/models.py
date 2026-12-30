"""Modelli trasversali di Timone."""

from django.conf import settings
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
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


class Storico(models.Model):
    """Chi ha fatto cosa e quando (A-09). Si scrive solo con `timone.core.storico.registra`.

    Nei `dettagli` mai IBAN, chiavi o token. `utente_reale` è chi agiva impersonando `utente`.
    """

    quando = models.DateTimeField(auto_now_add=True, db_index=True)
    utente = models.ForeignKey(
        settings.AUTH_USER_MODEL, models.SET_NULL, null=True, blank=True, related_name="+"
    )
    utente_reale = models.ForeignKey(
        settings.AUTH_USER_MODEL, models.SET_NULL, null=True, blank=True, related_name="+"
    )
    azione = models.CharField(max_length=60)
    descrizione = models.TextField(blank=True)
    dettagli = models.JSONField(default=dict, blank=True)
    tipo_oggetto = models.ForeignKey(ContentType, models.PROTECT, null=True, blank=True)
    id_oggetto = models.CharField(max_length=40, blank=True)
    oggetto = GenericForeignKey("tipo_oggetto", "id_oggetto")

    class Meta:
        verbose_name = "voce dello storico"
        verbose_name_plural = "storico"
        ordering = ("-quando", "-pk")
        indexes = (models.Index(fields=("tipo_oggetto", "id_oggetto"), name="storico_oggetto"),)

    def __str__(self) -> str:
        return self.azione
