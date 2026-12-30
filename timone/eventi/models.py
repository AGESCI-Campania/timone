"""Eventi: lo stesso oggetto per bilanci, note spese e liste E/G (D-41).

Capicampo e deleghe (D-42) si chiudono con una data, non si cancellano. Le modifiche passano da
`timone.eventi.services`, che tiene lo storico e le revoche a cascata.
"""

import datetime

from django.db import models
from django.db.models import Q
from django.utils import timezone

from timone.core.anno import anno_scout

GIORNI_DELEGA = 90  # dopo la fine dell'evento (D-42)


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


class EventoQuerySet(models.QuerySet["Evento"]):
    def correnti(self) -> EventoQuerySet:
        """Senza quelli uniti a un altro evento."""
        return self.filter(unito_a__isnull=True)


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
    scadenza_preventivo = models.DateField(null=True, blank=True)
    scadenza_consuntivo = models.DateField(null=True, blank=True)
    # Falso se l'ha creato un capo dalla nota spese, finché la segreteria non lo convalida (D-17)
    convalidato = models.BooleanField(default=True)
    unito_a = models.ForeignKey("self", models.PROTECT, null=True, blank=True, related_name="uniti")
    creato_da = models.ForeignKey(
        "accounts.User", models.SET_NULL, null=True, blank=True, related_name="+"
    )
    creato_il = models.DateTimeField(auto_now_add=True)

    objects = EventoQuerySet.as_manager()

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
            models.CheckConstraint(
                condition=Q(scadenza_preventivo__isnull=True)
                | Q(scadenza_consuntivo__isnull=True)
                | Q(scadenza_consuntivo__gt=models.F("scadenza_preventivo")),
                name="evento_scadenze",
                violation_error_message="La scadenza del consuntivo deve essere successiva a "
                "quella del preventivo.",
            ),
        )

    def __str__(self) -> str:
        return self.titolo

    @property
    def anno(self) -> int | None:
        """Anno scout della fine dell'evento."""
        giorno = self.al or self.dal
        return anno_scout(giorno) if giorno else None

    @property
    def link_buonacaccia(self) -> str:
        from .buonacaccia import link

        return link(self.codice_buonacaccia) if self.codice_buonacaccia else ""


class CapoCampoQuerySet(models.QuerySet["CapoCampo"]):
    def attivi(self) -> CapoCampoQuerySet:
        return self.filter(tolto_il__isnull=True)


class CapoCampo(models.Model):
    """Uno dei due capicampo. Il posto non dice nulla sul genere: segue le colonne del file."""

    evento = models.ForeignKey(Evento, models.PROTECT, related_name="capicampo")
    capo = models.ForeignKey("anagrafica.Capo", models.PROTECT, related_name="eventi_da_capocampo")
    posto = models.PositiveSmallIntegerField()
    dal = models.DateTimeField(auto_now_add=True)
    tolto_il = models.DateTimeField(null=True, blank=True)

    objects = CapoCampoQuerySet.as_manager()

    class Meta:
        verbose_name = "capocampo"
        verbose_name_plural = "capicampo"
        ordering = ("evento", "posto", "pk")
        constraints = (
            models.CheckConstraint(condition=Q(posto__in=(1, 2)), name="capocampo_posto"),
            models.UniqueConstraint(
                fields=("evento", "posto"),
                condition=Q(tolto_il__isnull=True),
                name="capocampo_un_posto",
            ),
            models.UniqueConstraint(
                fields=("evento", "capo"),
                condition=Q(tolto_il__isnull=True),
                name="capocampo_una_volta",
            ),
        )

    def __str__(self) -> str:
        return f"{self.evento}: {self.capo}"


class DelegaQuerySet(models.QuerySet["DelegaEvento"]):
    def aperte(self) -> DelegaQuerySet:
        return self.filter(chiusa_il__isnull=True, capocampo__tolto_il__isnull=True)

    def attive(self, giorno: datetime.date | None = None) -> DelegaQuerySet:
        """Aperte e non scadute. La scadenza segue la data di fine dell'evento, se cambia."""
        limite = (giorno or timezone.localdate()) - datetime.timedelta(days=GIORNI_DELEGA)
        return self.aperte().filter(
            Q(capocampo__evento__al__isnull=True) | Q(capocampo__evento__al__gte=limite)
        )


class DelegaEvento(models.Model):
    """Delega di un capocampo a un altro capo: una alla volta. Il delegato non delega."""

    class Motivo(models.TextChoices):
        REVOCATA = "REVOCATA", "Revocata"
        SCADUTA = "SCADUTA", "Scaduta"
        CAPOCAMPO_TOLTO = "CAPOCAMPO_TOLTO", "Capocampo non più in carica"

    capocampo = models.ForeignKey(CapoCampo, models.PROTECT, related_name="deleghe")
    delegato = models.ForeignKey("anagrafica.Capo", models.PROTECT, related_name="deleghe_evento")
    creata_il = models.DateTimeField(auto_now_add=True)
    # L'invito non è potuto partire (email mancante o di un altro account): decide la segreteria
    email_da_indicare = models.BooleanField(default=False)
    chiusa_il = models.DateTimeField(null=True, blank=True)
    motivo_chiusura = models.CharField(max_length=20, choices=Motivo, blank=True)

    objects = DelegaQuerySet.as_manager()

    class Meta:
        verbose_name = "delega per un evento"
        verbose_name_plural = "deleghe per gli eventi"
        ordering = ("-creata_il",)
        constraints = (
            models.UniqueConstraint(
                fields=("capocampo",),
                condition=Q(chiusa_il__isnull=True),
                name="delega_evento_una_alla_volta",
            ),
        )

    def __str__(self) -> str:
        return f"{self.capocampo} → {self.delegato}"

    @property
    def scade_il(self) -> datetime.date | None:
        fine = self.capocampo.evento.al
        return fine + datetime.timedelta(days=GIORNI_DELEGA) if fine else None


class ImportEventi(models.Model):
    """Un caricamento del file xlsx degli eventi, con anteprima e conferma."""

    class Stato(models.TextChoices):
        ANTEPRIMA = "ANTEPRIMA", "Da confermare"
        CONFERMATO = "CONFERMATO", "Confermato"
        ANNULLATO = "ANNULLATO", "Annullato"

    caricato_il = models.DateTimeField(auto_now_add=True)
    caricato_da = models.ForeignKey("accounts.User", models.SET_NULL, null=True, related_name="+")
    file = models.FileField(upload_to="import/eventi/", blank=True)
    stato = models.CharField(max_length=10, choices=Stato, default=Stato.ANTEPRIMA)
    concluso_il = models.DateTimeField(null=True, blank=True)
    riepilogo = models.JSONField(default=dict, blank=True)  # solo numeri, mai dati personali

    class Meta:
        verbose_name = "import degli eventi"
        verbose_name_plural = "import degli eventi"
        ordering = ("-caricato_il",)

    def __str__(self) -> str:
        return f"Import del {self.caricato_il:%d/%m/%Y}"


class ImpostazioniEventi(models.Model):
    """Impostazioni del modulo (una sola riga, pk=1). L'IBAN è cifrato con `core.cifratura`."""

    url_buonacaccia = models.CharField(
        "inizio del link agli eventi su BuonaCaccia",
        max_length=200,
        default="https://buonacaccia.net/event.aspx?e=",
    )
    iban_regione_cifrato = models.TextField(blank=True)
    intestatario_regione = models.CharField(
        max_length=150, default="AGESCI Comitato Regionale Campania"
    )

    class Meta:
        verbose_name = "impostazioni degli eventi"
        verbose_name_plural = "impostazioni degli eventi"
        constraints = (
            models.CheckConstraint(condition=Q(pk=1), name="impostazioni_eventi_riga_unica"),
        )

    def __str__(self) -> str:
        return "Impostazioni degli eventi"

    @classmethod
    def correnti(cls) -> ImpostazioniEventi:
        return cls.objects.get_or_create(pk=1)[0]
