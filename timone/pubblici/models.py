"""Pubblici (D-51) e Rover e Scolte caricati dalla segreteria (D-49, D-71)."""

from django.db import models
from django.db.models import Q

from timone.anagrafica.models import Sesso
from timone.organizzazione.models import Gruppo


class Destinatari(models.TextChoices):
    """Capi oppure Rover e Scolte, mai insieme (D-73). È anche il criterio della branca."""

    CAPI = "CAPI", "Capi"
    RS = "RS", "Rover e Scolte"


class Pubblico(models.Model):
    """Un insieme di persone definito da criteri. I criteri si validano in `criteri.py`."""

    nome = models.CharField(max_length=100, unique=True)
    destinatari = models.CharField(max_length=4, choices=Destinatari, default=Destinatari.CAPI)
    criteri = models.JSONField(default=dict, blank=True)
    creato_da = models.ForeignKey(
        "accounts.User", models.SET_NULL, null=True, blank=True, related_name="+"
    )
    creato_il = models.DateTimeField(auto_now_add=True)
    aggiornato_il = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "pubblico"
        verbose_name_plural = "pubblici"
        ordering = ("nome",)

    def __str__(self) -> str:
        return self.nome

    @property
    def minori(self) -> bool:
        return self.destinatari == Destinatari.RS


class SocioGiovane(models.Model):
    """Rover o Scolta di almeno 16 anni con il consenso per iscrizione e attività.

    Li vedono solo segreteria e amministratore. Codice fiscale, indirizzi e genitori non si salvano.
    """

    codice_socio = models.CharField(max_length=12, unique=True)
    nome = models.CharField(max_length=100)
    cognome = models.CharField(max_length=100)
    sesso = models.CharField(max_length=1, choices=Sesso)
    data_nascita = models.DateField()
    email = models.EmailField(blank=True)
    gruppo = models.ForeignKey(Gruppo, models.PROTECT, related_name="giovani")
    anno_scout = models.PositiveSmallIntegerField(db_index=True)
    # Falso se non compare più nell'ultimo import
    attivo = models.BooleanField(default=True, db_index=True)
    ultimo_import_il = models.DateTimeField()  # da qui i 12 mesi di conservazione (A-08)

    class Meta:
        verbose_name = "Rover o Scolta"
        verbose_name_plural = "Rover e Scolte"
        ordering = ("cognome", "nome", "pk")

    def __str__(self) -> str:
        return f"Rover o Scolta {self.pk}"  # mai il nome: può finire in un log

    @property
    def nome_completo(self) -> str:
        return f"{self.nome} {self.cognome}"


class ImportGiovani(models.Model):
    """Un caricamento del CSV. Il file non si salva mai: contiene ragazzi e genitori.

    Fino alla conferma `righe` tiene solo ciò che si salverebbe; poi si svuota.
    """

    class Stato(models.TextChoices):
        ANTEPRIMA = "ANTEPRIMA", "Da confermare"
        CONFERMATO = "CONFERMATO", "Confermato"
        ANNULLATO = "ANNULLATO", "Annullato"

    caricato_il = models.DateTimeField(auto_now_add=True)
    caricato_da = models.ForeignKey("accounts.User", models.SET_NULL, null=True, related_name="+")
    anno_scout = models.PositiveSmallIntegerField(null=True)
    stato = models.CharField(max_length=10, choices=Stato, default=Stato.ANTEPRIMA)
    concluso_il = models.DateTimeField(null=True, blank=True)
    righe = models.JSONField(default=list, blank=True)
    anomalie = models.JSONField(default=list, blank=True)  # [riga, motivo], mai dati personali
    riepilogo = models.JSONField(default=dict, blank=True)  # solo numeri

    class Meta:
        verbose_name = "import di Rover e Scolte"
        verbose_name_plural = "import di Rover e Scolte"
        ordering = ("-caricato_il", "-pk")
        constraints = (
            models.CheckConstraint(
                condition=Q(stato="ANTEPRIMA") | Q(righe=[]), name="import_giovani_righe_svuotate"
            ),
        )

    def __str__(self) -> str:
        return f"Import del {self.caricato_il:%d/%m/%Y}"
