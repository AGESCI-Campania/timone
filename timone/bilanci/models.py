"""Bilanci degli eventi (D-39..D-45). Le modifiche passano da `services` e `transizioni`."""

from decimal import Decimal
from typing import Any

from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q

from timone.core.denaro import arrotonda
from timone.eventi.models import TipoEvento

from .voci import A_QUOTA, Causale, Conto, Fase, Voce


class FondoGestione(models.Model):
    """Fondo proposto per anno scout e tipo di evento. Se manca vale zero (D-43)."""

    anno_scout = models.PositiveSmallIntegerField()
    tipo = models.ForeignKey(TipoEvento, models.CASCADE, related_name="fondi")
    importo_cent = models.PositiveBigIntegerField()

    class Meta:
        verbose_name = "fondo gestione"
        verbose_name_plural = "fondi gestione"
        ordering = ("-anno_scout", "tipo")
        constraints = (
            models.UniqueConstraint(fields=("anno_scout", "tipo"), name="fondo_anno_tipo"),
        )

    def __str__(self) -> str:
        return f"{self.tipo} {self.anno_scout}"


class Bilancio(models.Model):
    """Una fase del bilancio di un evento. Le due righe nascono con l'evento.

    Una riga per fase e un solo campo `compilatore`: due compilatori insieme non possono esistere.
    """

    evento = models.ForeignKey("eventi.Evento", models.CASCADE, related_name="bilanci")
    fase = models.CharField(max_length=10, choices=Fase)
    compilatore = models.ForeignKey(
        "anagrafica.Capo", models.PROTECT, null=True, blank=True, related_name="bilanci_compilati"
    )
    aperto_il = models.DateTimeField(null=True, blank=True)  # primo compilatore indicato
    inviato_il = models.DateTimeField(null=True, blank=True)
    inviato_da = models.ForeignKey(
        "accounts.User", models.SET_NULL, null=True, blank=True, related_name="+"
    )
    # Copiata dal tipo all'invio: un tipo modificato dopo non cambia i bilanci già inviati
    variante = models.CharField(max_length=10, choices=TipoEvento.Variante, blank=True)
    note = models.TextField(blank=True, max_length=2000)
    # Solo consuntivo, Area Metodo: fatture e acquisti pagati dalla segreteria
    note_fatture = models.TextField(blank=True, max_length=1000)
    # Solo consuntivo in disavanzo: scritti a mano da chi compila (D-44)
    iban_cifrato = models.TextField(blank=True)
    intestatario = models.CharField(max_length=150, blank=True)
    ultimo_promemoria = models.DateField(null=True, blank=True)

    class Meta:
        verbose_name = "bilancio"
        verbose_name_plural = "bilanci"
        ordering = ("evento", "-fase")  # preventivo, poi consuntivo
        constraints = (
            models.UniqueConstraint(fields=("evento", "fase"), name="bilancio_una_fase"),
            models.CheckConstraint(
                condition=Q(inviato_il__isnull=True) | ~Q(variante=""),
                name="bilancio_inviato_con_variante",
            ),
            models.CheckConstraint(
                condition=Q(compilatore__isnull=True) | Q(aperto_il__isnull=False),
                name="bilancio_compilatore_apre",
            ),
        )

    def __str__(self) -> str:
        return f"{self.get_fase_display()} di {self.evento}"

    @property
    def scadenza(self):
        if self.fase == Fase.PREVENTIVO:
            return self.evento.scadenza_preventivo
        return self.evento.scadenza_consuntivo


class EntrataBilancio(models.Model):
    """Per le quote: numero, quota e (a consuntivo) conto. Per le altre: importi già divisi."""

    bilancio = models.ForeignKey(Bilancio, models.CASCADE, related_name="entrate")
    voce = models.CharField(max_length=20, choices=Voce)
    descrizione = models.CharField(max_length=150, blank=True)
    numero = models.PositiveIntegerField(default=0)
    quota_cent = models.PositiveBigIntegerField(default=0)
    conto = models.CharField(max_length=1, choices=Conto, default=Conto.CASSA)
    cassa_cent = models.PositiveBigIntegerField(default=0)
    banca_cent = models.PositiveBigIntegerField(default=0)

    class Meta:
        verbose_name = "entrata"
        verbose_name_plural = "entrate"
        ordering = ("bilancio", "pk")
        constraints = (
            models.UniqueConstraint(fields=("bilancio", "voce"), name="entrata_una_per_voce"),
        )

    def __str__(self) -> str:
        return self.get_voce_display()

    @property
    def importi(self) -> tuple[int, int]:
        """(cassa, banca) in centesimi."""
        if self.voce not in A_QUOTA:
            return self.cassa_cent, self.banca_cent
        importo = self.numero * self.quota_cent
        return (0, importo) if self.conto == Conto.BANCA else (importo, 0)


class RigaPrimaNota(models.Model):
    """Uscita. A preventivo il modello nazionale ha solo la cassa."""

    bilancio = models.ForeignKey(Bilancio, models.CASCADE, related_name="righe")
    descrizione = models.CharField(max_length=200)
    costo_unitario_cent = models.PositiveBigIntegerField("costo unitario")
    quantita = models.DecimalField(
        "quantità",
        max_digits=8,
        decimal_places=2,
        default=Decimal(1),
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    importo_cent = models.PositiveBigIntegerField(editable=False)
    causale = models.CharField(max_length=3, choices=Causale)
    conto = models.CharField(max_length=1, choices=Conto, default=Conto.CASSA)

    class Meta:
        verbose_name = "riga di prima nota"
        verbose_name_plural = "righe di prima nota"
        ordering = ("bilancio", "pk")
        constraints = (
            models.CheckConstraint(condition=Q(quantita__gt=0), name="riga_quantita_positiva"),
        )

    def __str__(self) -> str:
        return self.descrizione

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.importo_cent = arrotonda(self.costo_unitario_cent * Decimal(self.quantita))
        super().save(*args, **kwargs)


class DatiSegreteria(models.Model):
    """Campi delle statistiche che compila la segreteria (D-44)."""

    evento = models.OneToOneField(
        "eventi.Evento", models.CASCADE, related_name="dati_segreteria", primary_key=True
    )
    anticipo_ristorni_cent = models.PositiveBigIntegerField(
        "anticipo dei ristorni da BuonaCaccia", default=0
    )
    da_richiedere_cent = models.PositiveBigIntegerField(
        "quota da richiedere alla segreteria per differenza", default=0
    )
    da_restituire_cent = models.PositiveBigIntegerField(
        "quote di iscrizione o partecipazione da restituire alla segreteria", default=0
    )
    diritti_segreteria_cent = models.PositiveBigIntegerField(
        "quote da diritti di segreteria", default=0
    )
    spese_a_carico_cent = models.PositiveBigIntegerField(
        "spese a carico regionale o nazionale", default=0
    )
    annullamenti_cent = models.PositiveBigIntegerField(
        "quote per annullamenti sotto i 3 giorni", default=0
    )

    class Meta:
        verbose_name = "dati della segreteria"
        verbose_name_plural = "dati della segreteria"

    def __str__(self) -> str:
        return f"Dati della segreteria: {self.evento}"


class DocumentoGenerato(models.Model):
    """PDF definitivo. Se la fase si riapre resta, ma non è più quello valido."""

    class Tipo(models.TextChoices):
        PREVENTIVO = "PREVENTIVO", "Bilancio preventivo"
        CONSUNTIVO = "CONSUNTIVO", "Bilancio consuntivo"
        DICHIARAZIONE = "DICHIARAZIONE", "Dichiarazione sul saldo"

    evento = models.ForeignKey("eventi.Evento", models.PROTECT, related_name="documenti_bilancio")
    tipo = models.CharField(max_length=15, choices=Tipo)
    file = models.FileField(upload_to="bilanci/")
    # Contiene l'IBAN scritto dai capicampo: chi ha la sola lettura non lo scarica
    riservato = models.BooleanField(default=False)
    creato_il = models.DateTimeField(auto_now_add=True)
    creato_da = models.ForeignKey(
        "accounts.User", models.SET_NULL, null=True, blank=True, related_name="+"
    )
    superato_il = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "documento del bilancio"
        verbose_name_plural = "documenti dei bilanci"
        ordering = ("evento", "creato_il")
        constraints = (
            models.UniqueConstraint(
                fields=("evento", "tipo"),
                condition=Q(superato_il__isnull=True),
                name="documento_uno_valido",
            ),
        )

    def __str__(self) -> str:
        return self.get_tipo_display()
