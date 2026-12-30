"""Capi, codici socio, censimenti e incarichi regionali (D-10, D-12, D-14, D-68).

`Capo` è la persona: account, note e incarichi puntano sempre qui. Una persona può avere più
codici socio (D-68): vale quello con l'anno di censimento più alto, `Capo.codice_valido`.
"""

from typing import Any

from django.db import models
from django.db.models import OuterRef, Q, Subquery

from timone.organizzazione.models import Gruppo


class Sesso(models.TextChoices):
    M = "M", "Maschile"
    F = "F", "Femminile"


class CapoQuerySet(models.QuerySet["Capo"]):
    def attivi(self) -> CapoQuerySet:
        return self.filter(attivo=True, anonimizzato_il__isnull=True)

    def cerca(self, testo: str) -> CapoQuerySet:
        """Nome, cognome o codice socio: tutte le parole devono corrispondere."""
        trovati = self
        for parola in testo.split():
            trovati = trovati.filter(
                Q(nome__icontains=parola)
                | Q(cognome__icontains=parola)
                | Q(codici__codice__startswith=parola)
            )
        return trovati.distinct()

    def con_censimento(self) -> Any:
        """CapoQuerySet; annota l'ultimo censimento (`cens_id`, `cens_anno`, `cens_gruppo`, `cens_zona`)."""
        ultimo = Censimento.objects.filter(codice=OuterRef("codice_valido")).order_by("-anno_scout")
        return self.annotate(
            cens_id=Subquery(ultimo.values("pk")[:1]),
            cens_anno=Subquery(ultimo.values("anno_scout")[:1]),
            cens_gruppo=Subquery(ultimo.values("gruppo_id")[:1]),
            cens_zona=Subquery(ultimo.values("gruppo__zona_id")[:1]),
        )


def visibili(utente: Any) -> CapoQuerySet:
    """L'anagrafica la vedono solo segreteria e amministratore (§ 8)."""
    from timone.accounts.permessi import e_segreteria

    capi = Capo.objects.filter(anonimizzato_il__isnull=True, unito_a__isnull=True)
    return capi if e_segreteria(utente) else capi.none()


class Capo(models.Model):
    """Socio adulto. I dati vengono dall'ultimo import; qui non si correggono a mano."""

    nome = models.CharField(max_length=100)
    cognome = models.CharField(max_length=100)
    sesso = models.CharField(max_length=1, choices=Sesso)
    data_nascita = models.DateField(null=True, blank=True)
    codice_fiscale = models.CharField(max_length=16, blank=True)
    email = models.EmailField(blank=True)
    cellulare = models.CharField(max_length=30, blank=True)
    attivo = models.BooleanField(default=True, db_index=True)
    codice_valido = models.OneToOneField(
        "CodiceSocio", models.PROTECT, null=True, related_name="+", verbose_name="codice socio"
    )
    # D-68: riga lasciata da un collegamento fra due codici, tenuta solo per poterlo annullare.
    # Non è attiva e non ha codici: codici, account e documenti sono della persona indicata qui
    unito_a = models.ForeignKey(
        "self", models.PROTECT, null=True, blank=True, related_name="uniti", editable=False
    )
    # A-08: i dati della persona si tolgono, i documenti contabili restano collegati alla riga
    anonimizzato_il = models.DateTimeField(null=True, blank=True)
    aggiornato_il = models.DateTimeField(auto_now=True)

    objects = CapoQuerySet.as_manager()

    class Meta:
        verbose_name = "capo"
        verbose_name_plural = "capi"
        ordering = ("cognome", "nome", "pk")
        indexes = (
            models.Index(fields=("cognome", "nome", "data_nascita"), name="capo_identita"),
            models.Index(fields=("codice_fiscale",), name="capo_codice_fiscale"),
        )

    def __str__(self) -> str:
        return f"{self.cognome} {self.nome}"

    @property
    def nome_completo(self) -> str:
        return f"{self.nome} {self.cognome}"

    @property
    def codice_socio(self) -> str:
        return self.codice_valido.codice if self.codice_valido else ""

    @property
    def censimento(self) -> Censimento | None:
        """Il più recente: `codice_valido` è sempre quello con l'anno più alto."""
        return (
            Censimento.objects.filter(codice=self.codice_valido_id)
            .select_related("gruppo__zona")
            .order_by("-anno_scout")
            .first()
            if self.codice_valido_id
            else None
        )


class CodiceSocio(models.Model):
    codice = models.CharField("codice socio", max_length=12, unique=True)
    capo = models.ForeignKey(Capo, models.PROTECT, related_name="codici")

    class Meta:
        verbose_name = "codice socio"
        verbose_name_plural = "codici socio"
        ordering = ("codice",)

    def __str__(self) -> str:
        return self.codice


class Censimento(models.Model):
    class Stato(models.TextChoices):
        PRECENSITO = "P", "Precensito"
        RINNOVO = "R", "Rinnovo adesione"
        NUOVO = "N", "Nuova adesione"

    codice = models.ForeignKey(CodiceSocio, models.CASCADE, related_name="censimenti")
    anno_scout = models.PositiveSmallIntegerField()
    gruppo = models.ForeignKey(Gruppo, models.PROTECT, related_name="censimenti")
    stato = models.CharField(max_length=1, choices=Stato)
    consenso_2a = models.BooleanField("iscrizione e attività")
    consenso_2b = models.BooleanField("foto e video")
    consenso_2c = models.BooleanField("comunicazioni commerciali")
    consenso_riviste = models.BooleanField("riviste")

    class Meta:
        verbose_name = "censimento"
        verbose_name_plural = "censimenti"
        ordering = ("-anno_scout",)
        constraints = (
            models.UniqueConstraint(fields=("codice", "anno_scout"), name="censimento_unico"),
        )

    def __str__(self) -> str:
        return f"{self.codice} {self.anno_scout}"


class PossibileDoppione(models.Model):
    """Coppia segnalata (D-68). Decide sempre la segreteria."""

    class Esito(models.TextChoices):
        APERTO = "APERTO", "Da controllare"
        COLLEGATI = "COLLEGATI", "Stessa persona"
        DIVERSI = "DIVERSI", "Persone diverse"

    codice_a = models.ForeignKey(CodiceSocio, models.CASCADE, related_name="+")
    codice_b = models.ForeignKey(CodiceSocio, models.CASCADE, related_name="+")
    stesso_codice_fiscale = models.BooleanField()
    esito = models.CharField(max_length=10, choices=Esito, default=Esito.APERTO)
    creato_il = models.DateTimeField(auto_now_add=True)
    deciso_il = models.DateTimeField(null=True, blank=True)
    # Che cosa ha spostato il collegamento, per annullarlo: solo identificativi, mai dati personali
    spostati = models.JSONField(default=dict, blank=True, editable=False)

    class Meta:
        verbose_name = "possibile doppione"
        verbose_name_plural = "possibili doppioni"
        ordering = ("-stesso_codice_fiscale", "-creato_il")
        constraints = (
            models.UniqueConstraint(fields=("codice_a", "codice_b"), name="doppione_unico"),
            models.CheckConstraint(
                condition=Q(codice_a__lt=models.F("codice_b")), name="doppione_ordinato"
            ),
        )

    def __str__(self) -> str:
        return f"{self.codice_a} / {self.codice_b}"


class TipoIncarico(models.Model):
    """Incarichi regionali (D-12). Il `codice` dei tipi di sistema non si cambia."""

    class Posti(models.TextChoices):
        DIARCHIA = "DIARCHIA", "Un posto maschile e uno femminile"
        SINGOLO = "SINGOLO", "Una persona sola"
        LIBERO = "LIBERO", "Senza limiti"

    IRO = "IRO"
    RR = "RR"

    codice = models.SlugField(max_length=30, unique=True)
    nome = models.CharField(max_length=100, unique=True)
    posti = models.CharField(max_length=10, choices=Posti)
    settore = models.BooleanField(default=False)
    di_sistema = models.BooleanField(default=False, editable=False)
    attivo = models.BooleanField(default=True)
    ordine = models.PositiveSmallIntegerField(default=100)

    class Meta:
        verbose_name = "tipo di incarico"
        verbose_name_plural = "tipi di incarico"
        ordering = ("ordine", "nome")

    def __str__(self) -> str:
        return self.nome


class IncaricoQuerySet(models.QuerySet["Incarico"]):
    def attivi(self, giorno) -> IncaricoQuerySet:
        return self.filter(dal__lte=giorno).filter(Q(al__isnull=True) | Q(al__gte=giorno))


class Incarico(models.Model):
    """Il posto occupato segue il sesso del capo. Le sovrapposizioni le vieta il servizio."""

    capo = models.ForeignKey(Capo, models.PROTECT, related_name="incarichi")
    tipo = models.ForeignKey(TipoIncarico, models.PROTECT, related_name="incarichi")
    dal = models.DateField()
    al = models.DateField(null=True, blank=True)

    objects = IncaricoQuerySet.as_manager()

    class Meta:
        verbose_name = "incarico regionale"
        verbose_name_plural = "incarichi regionali"
        ordering = ("tipo", "-dal")
        constraints = (
            models.CheckConstraint(
                condition=Q(al__isnull=True) | Q(al__gte=models.F("dal")),
                name="incarico_date",
                violation_error_message="La fine viene prima dell'inizio.",
            ),
        )

    def __str__(self) -> str:
        return f"{self.tipo}: {self.capo}"


class BeneficiarioEsterno(models.Model):
    """Persona non socia, senza account (D-09). La nota la compila la segreteria."""

    nome = models.CharField(max_length=100)
    cognome = models.CharField(max_length=100)
    codice_fiscale = models.CharField(max_length=16, blank=True)
    email = models.EmailField(blank=True)
    note = models.CharField(max_length=200, blank=True)
    attivo = models.BooleanField(default=True)
    anonimizzato_il = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "beneficiario esterno"
        verbose_name_plural = "beneficiari esterni"
        ordering = ("cognome", "nome")

    def __str__(self) -> str:
        return f"{self.cognome} {self.nome}"


class ImportAnagrafica(models.Model):
    """Un caricamento del CSV. Il file si elimina dopo 30 giorni, o subito se contiene ragazzi."""

    class Stato(models.TextChoices):
        ANTEPRIMA = "ANTEPRIMA", "Da confermare"
        CONFERMATO = "CONFERMATO", "Confermato"
        ANNULLATO = "ANNULLATO", "Annullato"

    caricato_il = models.DateTimeField(auto_now_add=True)
    caricato_da = models.ForeignKey("accounts.User", models.SET_NULL, null=True, related_name="+")
    file = models.FileField(upload_to="import/anagrafica/", blank=True)
    impronta = models.CharField(max_length=64)
    anno_scout = models.PositiveSmallIntegerField(null=True)
    stato = models.CharField(max_length=10, choices=Stato, default=Stato.ANTEPRIMA)
    concluso_il = models.DateTimeField(null=True, blank=True)
    righe_ragazzi = models.PositiveIntegerField(default=0)
    # Vero anche se una riga illeggibile o di branca sconosciuta potrebbe essere di un ragazzo
    file_da_eliminare_subito = models.BooleanField(default=False)
    riepilogo = models.JSONField(default=dict, blank=True)  # solo numeri, mai dati personali

    class Meta:
        verbose_name = "import dell'anagrafica"
        verbose_name_plural = "import dell'anagrafica"
        ordering = ("-caricato_il",)
        constraints = (
            models.UniqueConstraint(
                fields=("stato",),
                condition=Q(stato="ANTEPRIMA"),
                name="import_uno_alla_volta",
                violation_error_message="C'è già un import da confermare o annullare.",
            ),
        )

    def __str__(self) -> str:
        return f"Import del {self.caricato_il:%d/%m/%Y}"
