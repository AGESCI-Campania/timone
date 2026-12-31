"""Nota spese (D-17..D-25), portata da segreteria-hirpinia (commit bcd83fe).

Importi in centesimi interi. Lo stato cambia solo da `transizioni.py`: i metodi `@transition`
dicono quali passaggi esistono, permessi ed effetti stanno nel servizio.
"""

import logging
from decimal import Decimal
from typing import ClassVar

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone
from django_fsm import FSMField, FSMModelMixin, transition

from timone.core.cifratura import ValoreIllegibile, cifra, decifra

from . import iban

log = logging.getLogger("timone.note_spese")

UTENTE = settings.AUTH_USER_MODEL


def giorni_iniziali() -> list[int]:
    """Lunedì e giovedì."""
    return [0, 3]


class Impostazioni(models.Model):
    """Una sola riga (pk=1). La regola la cambiano Incaricati all'Organizzazione o amministratore."""

    class Regola(models.TextChoices):
        SINGOLA = "SINGOLA", "Basta uno degli incaricati"
        DOPPIA = "DOPPIA", "Servono entrambi gli incaricati"

    regola = models.CharField(
        "autorizzazione", max_length=10, choices=Regola, default=Regola.SINGOLA
    )
    originali = models.BooleanField(
        "tieni traccia degli originali di carta",
        default=True,
        help_text="Se mancano compare un avviso: la nota si può pagare lo stesso.",
    )
    # Riepilogo a segreteria e a chi autorizza (D-25): 0 = lunedì. Nessun giorno = spento
    riepilogo_giorni = models.JSONField(default=giorni_iniziali, blank=True)
    riepilogo_ora = models.PositiveSmallIntegerField(default=8)
    riepilogo_inviato_il = models.DateField(null=True, blank=True, editable=False)

    class Meta:
        verbose_name = "impostazioni delle note spese"
        verbose_name_plural = "impostazioni delle note spese"
        constraints = (models.CheckConstraint(condition=Q(pk=1), name="note_impostazioni_unica"),)

    def __str__(self) -> str:
        return "Impostazioni delle note spese"

    @classmethod
    def correnti(cls) -> Impostazioni:
        return cls.objects.get_or_create(pk=1)[0]


class AnnoNote(models.Model):
    """Per anno scout: ultimo numero assegnato e chiusura. La riga bloccata mette in fila gli invii."""

    anno = models.PositiveSmallIntegerField(unique=True)
    ultimo_numero = models.PositiveIntegerField(default=0)
    chiuso_il = models.DateTimeField(null=True, blank=True)
    chiuso_da = models.ForeignKey(UTENTE, models.SET_NULL, null=True, blank=True, related_name="+")
    bozze_decadute = models.PositiveIntegerField(default=0)

    class Meta:
        verbose_name = "anno delle note spese"
        verbose_name_plural = "anni delle note spese"
        ordering = ("-anno",)

    def __str__(self) -> str:
        return str(self.anno)


class CategoriaSpesa(models.Model):
    """Albero di categorie. `codice` c'è solo per quelle iniziali, così il nome si può cambiare."""

    class Calcolo(models.TextChoices):
        DOCUMENTO = "DOCUMENTO", "Importo scritto dal capo"
        ANDATA_RITORNO = "ANDATA_RITORNO", "Auto, andata e ritorno"
        ALTRO_SPOSTAMENTO = "ALTRO_SPOSTAMENTO", "Auto, altri spostamenti"

    codice = models.SlugField(max_length=30, unique=True, null=True, blank=True, editable=False)
    nome = models.CharField(max_length=100)
    padre = models.ForeignKey("self", models.PROTECT, null=True, blank=True, related_name="figlie")
    calcolo = models.CharField(max_length=20, choices=Calcolo, default=Calcolo.DOCUMENTO)
    richiede_giustificativo = models.BooleanField("serve il giustificativo", default=True)
    richiede_tratta = models.BooleanField("serve la tratta", default=False)
    richiede_descrizione = models.BooleanField("serve la descrizione", default=False)
    attiva = models.BooleanField(default=True)
    ordine = models.PositiveSmallIntegerField(default=100)

    class Meta:
        verbose_name = "categoria di spesa"
        verbose_name_plural = "categorie di spesa"
        ordering = ("ordine", "nome")
        constraints = (
            models.UniqueConstraint(
                fields=("padre", "nome"), nulls_distinct=False, name="categoria_unica"
            ),
        )

    def __str__(self) -> str:
        return self.nome

    def clean(self) -> None:
        nodo, passati = self.padre, {self.pk}
        while nodo is not None:
            if nodo.pk in passati:
                raise ValidationError({"padre": "La categoria finirebbe sotto sé stessa."})
            passati.add(nodo.pk)
            nodo = nodo.padre

    @property
    def in_auto(self) -> bool:
        return self.calcolo != self.Calcolo.DOCUMENTO


class TariffaChilometrica(models.Model):
    """Centesimi al chilometro per fascia, con date di validità (D-20)."""

    class Fascia(models.TextChoices):
        TRE_O_PIU = "TRE_O_PIU", "3 o più occupanti"
        BREVE = "BREVE", "1 o 2 occupanti, fino a 200 km"
        LUNGA = "LUNGA", "1 o 2 occupanti, oltre 200 km"

    fascia = models.CharField(max_length=10, choices=Fascia)
    centesimi_km = models.PositiveSmallIntegerField("centesimi al chilometro")
    dal = models.DateField("valida dal")
    al = models.DateField("valida fino al", null=True, blank=True)

    class Meta:
        verbose_name = "tariffa chilometrica"
        verbose_name_plural = "tariffe chilometriche"
        ordering = ("fascia", "-dal")
        constraints = (
            models.UniqueConstraint(fields=("fascia", "dal"), name="tariffa_unica"),
            models.CheckConstraint(
                condition=Q(al__isnull=True) | Q(al__gte=models.F("dal")),
                name="tariffa_date",
                violation_error_message="La fine viene prima dell'inizio.",
            ),
        )

    def __str__(self) -> str:
        return f"{self.get_fascia_display()}, dal {self.dal:%d/%m/%Y}"

    def clean(self) -> None:
        if not self.dal:
            return
        altre = TariffaChilometrica.objects.filter(fascia=self.fascia).exclude(pk=self.pk)
        altre = altre.filter(Q(al__isnull=True) | Q(al__gte=self.dal))
        if self.al:
            altre = altre.filter(dal__lte=self.al)
        if altre.exists():
            raise ValidationError(
                "Il periodo si sovrappone a un'altra tariffa della stessa fascia: prima chiudi "
                "quella con una data di fine."
            )


class Localita(models.Model):
    """Comuni italiani (con codice ISTAT) e località estere cercate a parte (D-20)."""

    nome = models.CharField(max_length=150)
    nome_ricerca = models.CharField(max_length=150, db_index=True, editable=False)
    sigla = models.CharField("sigla della provincia", max_length=2, blank=True)
    codice_istat = models.CharField(max_length=6, unique=True, null=True, blank=True)
    stato = models.CharField("Stato estero", max_length=100, blank=True)
    latitudine = models.DecimalField(max_digits=9, decimal_places=6)
    longitudine = models.DecimalField(max_digits=9, decimal_places=6)

    class Meta:
        verbose_name = "località"
        verbose_name_plural = "località"
        ordering = ("nome",)
        constraints = (
            models.UniqueConstraint(
                fields=("nome", "stato", "latitudine", "longitudine"),
                name="localita_unica",
            ),
        )

    def __str__(self) -> str:
        dove = self.sigla or self.stato
        return f"{self.nome} ({dove})" if dove else self.nome


class ConIban(models.Model):
    """IBAN cifrato (D-22). Si legge solo con `visibilita.iban_in_chiaro`."""

    iban_cifrato = models.TextField(blank=True, editable=False)
    intestatario = models.CharField("intestatario del conto", max_length=150, blank=True)

    class Meta:
        abstract = True

    def imposta_iban(self, valore: str) -> None:
        self.iban_cifrato = cifra(valore)

    def _iban(self) -> str:
        """Vuoto se manca o se è cifrato con un'altra chiave: così si può riscrivere."""
        try:
            return decifra(self.iban_cifrato)
        except ValoreIllegibile:
            log.error("IBAN non decifrabile: %s %s", type(self).__name__, self.pk)
            return ""

    @property
    def iban_mascherato(self) -> str:
        if not self.iban_cifrato:
            return ""
        return iban.maschera(self._iban()) or "non leggibile"


class ProfiloPagamento(ConIban):
    """IBAN proposto per le nuove note, di un capo o di un beneficiario esterno."""

    capo = models.OneToOneField(
        "anagrafica.Capo", models.CASCADE, null=True, blank=True, related_name="profilo_pagamento"
    )
    esterno = models.OneToOneField(
        "anagrafica.BeneficiarioEsterno",
        models.CASCADE,
        null=True,
        blank=True,
        related_name="profilo_pagamento",
    )
    aggiornato_il = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "dati per il pagamento"
        verbose_name_plural = "dati per il pagamento"
        constraints = (
            models.CheckConstraint(
                condition=Q(capo__isnull=False, esterno__isnull=True)
                | Q(capo__isnull=True, esterno__isnull=False),
                name="profilo_di_una_persona",
            ),
        )

    def __str__(self) -> str:
        return f"Dati per il pagamento {self.pk}"


class Stato(models.TextChoices):
    BOZZA = "BOZZA", "Bozza"
    INVIATA = "INVIATA", "Inviata"
    IN_VERIFICA = "IN_VERIFICA", "In verifica"
    DA_INTEGRARE = "DA_INTEGRARE", "Da integrare"
    DA_CONFERMARE = "DA_CONFERMARE", "Da confermare"
    APPROVATA = "APPROVATA", "Approvata, da autorizzare"
    AUTORIZZATA = "AUTORIZZATA", "Autorizzata, da pagare"
    LIQUIDATA = "LIQUIDATA", "Liquidata"
    RESPINTA = "RESPINTA", "Respinta"
    ANNULLATA = "ANNULLATA", "Annullata"
    DECADUTA = "DECADUTA", "Decaduta"


class Documento(FSMModelMixin, ConIban):
    """Ciò che note e anticipi hanno in comune: chi li riceve, verifica e autorizzazione."""

    PREFISSO: ClassVar[str]  # nello storico e nei codici delle email
    RIMANDATO: ClassVar[str]
    DA_AUTORIZZARE: ClassVar[str]
    articolo: ClassVar[str]

    per_conto = models.BooleanField(default=False)  # compilata dalla segreteria per altri
    approvata_da = models.ForeignKey(
        UTENTE, models.SET_NULL, null=True, blank=True, related_name="+"
    )
    motivo_respinta = models.TextField(blank=True)
    motivo_rinvio = models.TextField(blank=True)
    giro = models.PositiveSmallIntegerField(default=1)  # cresce a ogni rinvio di chi autorizza
    gruppo = models.CharField(max_length=100, blank=True)  # quello del momento, per il PDF

    class Meta:
        abstract = True

    @property
    def beneficiario(self) -> str:
        return str(self.capo or self.esterno)  # type: ignore[attr-defined]

    @property
    def intestatario_diverso(self) -> bool:
        """Confronta le parole, in qualsiasi ordine e senza accenti."""
        return bool(self.intestatario) and iban.parole(self.intestatario) != iban.parole(
            self.beneficiario
        )


class NotaSpese(Documento):  # type: ignore[django-manager-missing]
    """Le spese di una sola occasione (D-17). Una nota inviata non si elimina mai."""

    PREFISSO = "nota"
    RIMANDATO = "rimandata"
    DA_AUTORIZZARE = Stato.APPROVATA
    articolo = "la nota"

    numero = models.CharField(max_length=10, unique=True, null=True, blank=True)
    stato = FSMField(default=Stato.BOZZA, choices=Stato, protected=True, db_index=True)

    # Uno e uno solo dei due
    capo = models.ForeignKey(
        "anagrafica.Capo", models.PROTECT, null=True, blank=True, related_name="note_spese"
    )
    esterno = models.ForeignKey(
        "anagrafica.BeneficiarioEsterno",
        models.PROTECT,
        null=True,
        blank=True,
        related_name="note_spese",
    )
    evento = models.ForeignKey("eventi.Evento", models.PROTECT, related_name="note_spese")
    incarico = models.CharField(max_length=100)
    centro = models.ForeignKey(
        "centri.CentroDiCosto", models.PROTECT, null=True, blank=True, related_name="note_spese"
    )

    creata_il = models.DateTimeField(auto_now_add=True)
    creata_da = models.ForeignKey(UTENTE, models.SET_NULL, null=True, related_name="+")
    inviata_il = models.DateTimeField(null=True, blank=True)
    inviata_da = models.ForeignKey(UTENTE, models.SET_NULL, null=True, blank=True, related_name="+")

    rilievo_riga = models.ForeignKey(
        "RigaSpesa", models.SET_NULL, null=True, blank=True, related_name="+"
    )
    rilievo = models.TextField(blank=True)
    rilievo_il = models.DateTimeField(null=True, blank=True)

    originali_ricevuti_il = models.DateField(null=True, blank=True)

    anno_spesa = models.PositiveSmallIntegerField(null=True, blank=True)  # della prima spesa
    anno_pagamento = models.PositiveSmallIntegerField(null=True, blank=True)  # consuma il budget
    pagata_il = models.DateField(null=True, blank=True)
    riferimento_pagamento = models.CharField(max_length=60, blank=True)

    class Meta:
        verbose_name = "nota spese"
        verbose_name_plural = "note spese"
        ordering = ("-creata_il", "-pk")
        constraints = (
            models.CheckConstraint(
                condition=Q(capo__isnull=False, esterno__isnull=True)
                | Q(capo__isnull=True, esterno__isnull=False),
                name="nota_di_una_persona",
            ),
            models.CheckConstraint(
                condition=~Q(stato="LIQUIDATA")
                | Q(
                    pagata_il__isnull=False,
                    anno_pagamento__isnull=False,
                    numero__isnull=False,
                    centro__isnull=False,
                ),
                name="nota_pagata_completa",
            ),
        )

    def __str__(self) -> str:
        return f"Nota {self.numero}" if self.numero else "Nota in bozza"

    @property
    def percorso(self) -> str:
        return reverse("note_spese:dettaglio", args=[self.pk])

    @property
    def totale(self) -> int:
        """Spese riconosciute, senza togliere gli anticipi (`anticipi.conto`). Le righe senza importo si contano a parte: `righe_da_calcolare`."""
        return sum(r.importo or 0 for r in self.righe.all())

    @property
    def totale_richiesto(self) -> int:
        return sum(r.importo_richiesto or 0 for r in self.righe.all())

    @property
    def righe_da_calcolare(self) -> int:
        return sum(r.importo is None for r in self.righe.all())

    # --- Passaggi ammessi (D-18) --------------------------------------------------------

    @transition(field=stato, source=Stato.BOZZA, target=Stato.INVIATA)
    def _invia(self) -> None: ...

    @transition(field=stato, source=Stato.INVIATA, target=Stato.IN_VERIFICA)
    def _prendi_in_carico(self) -> None: ...

    @transition(field=stato, source=Stato.IN_VERIFICA, target=Stato.DA_INTEGRARE)
    def _chiedi_integrazione(self) -> None: ...

    @transition(field=stato, source=Stato.DA_INTEGRARE, target=Stato.IN_VERIFICA)
    def _integra(self) -> None: ...

    @transition(field=stato, source=Stato.IN_VERIFICA, target=Stato.DA_CONFERMARE)
    def _chiedi_conferma(self) -> None: ...

    @transition(field=stato, source=Stato.DA_CONFERMARE, target=Stato.IN_VERIFICA)
    def _conferma(self) -> None: ...

    @transition(field=stato, source=Stato.IN_VERIFICA, target=Stato.RESPINTA)
    def _respingi(self) -> None: ...

    @transition(field=stato, source=Stato.IN_VERIFICA, target=Stato.APPROVATA)
    def _approva(self) -> None: ...

    @transition(field=stato, source=Stato.APPROVATA, target=Stato.IN_VERIFICA)
    def _rimanda(self) -> None: ...

    @transition(field=stato, source=Stato.APPROVATA, target=Stato.AUTORIZZATA)
    def _autorizza(self) -> None: ...

    @transition(field=stato, source=Stato.AUTORIZZATA, target=Stato.LIQUIDATA)
    def _liquida(self) -> None: ...

    @transition(field=stato, source=[Stato.BOZZA, Stato.INVIATA], target=Stato.ANNULLATA)
    def _annulla(self) -> None: ...

    @transition(field=stato, source=Stato.BOZZA, target=Stato.DECADUTA)
    def _decadi(self) -> None: ...


class LinkNota(models.Model):
    """Il link con cui una persona senza account compila la propria nota. La chiave non si salva: si
    ricava da `pk` e `versione` (`link.py`), quindi una versione nuova annulla i link di prima."""

    class Verifica(models.TextChoices):
        CODICE = "CODICE", "Codice ricevuto via email"
        ACCESSO = "ACCESSO", "Accesso a Timone"
        SEGRETERIA = "SEGRETERIA", "Verifica della segreteria"

    nota = models.OneToOneField(NotaSpese, models.CASCADE, related_name="link")
    email = models.EmailField()
    versione = models.PositiveIntegerField(default=1)
    creato_il = models.DateTimeField(auto_now_add=True)
    scade_il = models.DateTimeField()
    annullato_il = models.DateTimeField(null=True, blank=True)
    # Prima apertura in bozza: da qui la nota può averla scritta chiunque avesse il link
    aperto_il = models.DateTimeField(null=True, blank=True)

    codice_impronta = models.CharField(max_length=64, blank=True)
    codice_scade_il = models.DateTimeField(null=True, blank=True)
    codice_tentativi = models.PositiveSmallIntegerField(default=0)

    verificata_il = models.DateTimeField(null=True, blank=True)
    verifica = models.CharField(max_length=10, choices=Verifica, blank=True)

    class Meta:
        verbose_name = "link di una nota"
        verbose_name_plural = "link delle note"

    def __str__(self) -> str:
        return f"Link della nota {self.nota_id}"

    @property
    def valido(self) -> bool:
        return self.annullato_il is None and self.scade_il > timezone.now()

    @property
    def da_verificare(self) -> bool:
        """Finché è così la nota non si può approvare."""
        return self.aperto_il is not None and self.verificata_il is None


class RigaSpesa(models.Model):
    """Una spesa. Per l'auto l'importo lo calcola `chilometri.py`; vuoto = non ancora calcolabile."""

    nota = models.ForeignKey(NotaSpese, models.CASCADE, related_name="righe")
    categoria = models.ForeignKey(CategoriaSpesa, models.PROTECT, related_name="righe")
    data = models.DateField()
    descrizione = models.CharField(max_length=500, blank=True)
    tratta = models.CharField(max_length=200, blank=True)

    partenza = models.ForeignKey(Localita, models.PROTECT, null=True, blank=True, related_name="+")
    arrivo = models.ForeignKey(Localita, models.PROTECT, null=True, blank=True, related_name="+")
    targa = models.CharField(max_length=15, blank=True)
    # La distanza si congela al primo calcolo; la segreteria può correggerla (D-20)
    distanza_km = models.DecimalField(max_digits=6, decimal_places=1, null=True, blank=True)
    distanza_fonte = models.CharField(max_length=30, blank=True)
    distanza_il = models.DateTimeField(null=True, blank=True)
    distanza_corretta_km = models.DecimalField(
        max_digits=6, decimal_places=1, null=True, blank=True
    )
    fascia = models.CharField(max_length=10, choices=TariffaChilometrica.Fascia, blank=True)
    centesimi_km = models.PositiveSmallIntegerField(null=True, blank=True)

    importo = models.PositiveIntegerField(null=True, blank=True)
    importo_originale = models.PositiveIntegerField(null=True, blank=True)  # prima correzione
    corretta = models.BooleanField(default=False)
    importo_a_mano = models.BooleanField(default=False)  # riga auto: non si ricalcola più

    class Meta:
        verbose_name = "riga di spesa"
        verbose_name_plural = "righe di spesa"
        ordering = ("data", "pk")

    def __str__(self) -> str:
        return f"{self.categoria} del {self.data:%d/%m/%Y}"

    @property
    def km(self) -> Decimal | None:
        if self.distanza_corretta_km is not None:
            return self.distanza_corretta_km
        return self.distanza_km

    @property
    def importo_richiesto(self) -> int | None:
        return self.importo_originale if self.corretta else self.importo

    @property
    def occupanti(self) -> int:
        """Conducente incluso: chi guida non è tra i passeggeri."""
        return len(self.passeggeri.all()) + 1

    @property
    def manca_giustificativo(self) -> bool:
        return self.categoria.richiede_giustificativo and not self.allegati.all()


class Passeggero(models.Model):
    """`nome` resta anche se il capo viene anonimizzato: serve al documento contabile."""

    riga = models.ForeignKey(RigaSpesa, models.CASCADE, related_name="passeggeri")
    capo = models.ForeignKey(
        "anagrafica.Capo", models.PROTECT, null=True, blank=True, related_name="+"
    )
    nome = models.CharField(max_length=200)

    class Meta:
        verbose_name = "passeggero"
        verbose_name_plural = "passeggeri"
        ordering = ("pk",)
        constraints = (models.UniqueConstraint(fields=("riga", "capo"), name="passeggero_unico"),)

    def __str__(self) -> str:
        return self.nome


class Allegato(models.Model):
    """Giustificativo di una nota; può coprire più righe della stessa nota (D-21)."""

    nota = models.ForeignKey(NotaSpese, models.CASCADE, related_name="allegati")
    righe = models.ManyToManyField(RigaSpesa, related_name="allegati")
    file = models.FileField(upload_to="note-spese/%Y/")
    nome = models.CharField(max_length=150)
    tipo = models.CharField(max_length=30)
    caricato_il = models.DateTimeField(auto_now_add=True)
    caricato_da = models.ForeignKey(UTENTE, models.SET_NULL, null=True, related_name="+")

    class Meta:
        verbose_name = "giustificativo"
        verbose_name_plural = "giustificativi"
        ordering = ("pk",)

    def __str__(self) -> str:
        return self.nome


class Firma(models.Model):
    """Una firma (D-19). `titolare` è chi occupa il posto; `utente` può essere un suo delegato."""

    giro = models.PositiveSmallIntegerField()
    organo = models.CharField(max_length=5)  # IRO, RR, ADMIN
    titolare = models.ForeignKey(
        "anagrafica.Capo", models.PROTECT, null=True, blank=True, related_name="+"
    )
    utente = models.ForeignKey(UTENTE, models.PROTECT, related_name="+")
    nome = models.CharField(max_length=200)  # come compare sul PDF
    quando = models.DateTimeField(auto_now_add=True)

    class Meta:
        abstract = True
        ordering = ("quando", "pk")

    def __str__(self) -> str:
        return self.nome


class Autorizzazione(Firma):
    nota = models.ForeignKey(NotaSpese, models.PROTECT, related_name="autorizzazioni")

    class Meta(Firma.Meta):
        verbose_name = "autorizzazione"
        verbose_name_plural = "autorizzazioni"
        constraints = (
            models.UniqueConstraint(
                fields=("nota", "giro", "titolare"), name="autorizzazione_per_titolare"
            ),
            models.UniqueConstraint(
                fields=("nota", "giro", "utente"), name="autorizzazione_per_utente"
            ),
        )


# --- Anticipi (D-23) ------------------------------------------------------------------------


class StatoAnticipo(models.TextChoices):
    RICHIESTO = "RICHIESTO", "Richiesto"
    IN_VERIFICA = "IN_VERIFICA", "In verifica"
    APPROVATO = "APPROVATO", "Approvato, da autorizzare"
    AUTORIZZATO = "AUTORIZZATO", "Autorizzato, da erogare"
    EROGATO = "EROGATO", "Erogato, da chiudere"
    CHIUSO = "CHIUSO", "Chiuso"
    RESPINTO = "RESPINTO", "Respinto"
    ANNULLATO = "ANNULLATO", "Annullato"


class Anticipo(Documento):  # type: ignore[django-manager-missing]
    """Denaro dato prima dell'evento. Lo stato cambia solo da `anticipi.py`.

    `nota` e `scalato` si scrivono quando una nota viene approvata: `scalato` è la parte di spese
    coperta da questo anticipo. Ciò che avanza (`da_restituire`) lo restituisce il capo.
    """

    PREFISSO = "anticipo"
    RIMANDATO = "rimandato"
    DA_AUTORIZZARE = StatoAnticipo.APPROVATO
    articolo = "l'anticipo"

    stato = FSMField(
        default=StatoAnticipo.RICHIESTO, choices=StatoAnticipo, protected=True, db_index=True
    )
    # Uno e uno solo dei due
    capo = models.ForeignKey(
        "anagrafica.Capo", models.PROTECT, null=True, blank=True, related_name="anticipi"
    )
    esterno = models.ForeignKey(
        "anagrafica.BeneficiarioEsterno",
        models.PROTECT,
        null=True,
        blank=True,
        related_name="anticipi",
    )
    evento = models.ForeignKey("eventi.Evento", models.PROTECT, related_name="anticipi")
    centro = models.ForeignKey(
        "centri.CentroDiCosto", models.PROTECT, null=True, blank=True, related_name="anticipi"
    )
    scopo = models.CharField("a che cosa serve", max_length=500)
    importo_richiesto = models.PositiveIntegerField()
    importo = models.PositiveIntegerField()  # la segreteria può correggerlo in verifica

    creato_il = models.DateTimeField(auto_now_add=True)
    creato_da = models.ForeignKey(UTENTE, models.SET_NULL, null=True, related_name="+")

    erogato_il = models.DateField(null=True, blank=True)
    riferimento = models.CharField(max_length=60, blank=True)
    anno_erogazione = models.PositiveSmallIntegerField(null=True, blank=True)  # impegna il budget

    nota = models.ForeignKey(
        NotaSpese, models.PROTECT, null=True, blank=True, related_name="anticipi"
    )
    scalato = models.PositiveIntegerField(default=0)
    restituito_il = models.DateField(null=True, blank=True)
    riferimento_restituzione = models.CharField(max_length=60, blank=True)
    # Anno scout dell'ultimo fatto (richiesta, erogazione, chiusura): da qui i dieci anni di A-08
    ultimo_anno = models.PositiveSmallIntegerField()

    class Meta:
        verbose_name = "anticipo"
        verbose_name_plural = "anticipi"
        ordering = ("-creato_il", "-pk")
        constraints = (
            models.CheckConstraint(
                condition=Q(capo__isnull=False, esterno__isnull=True)
                | Q(capo__isnull=True, esterno__isnull=False),
                name="anticipo_di_una_persona",
            ),
            models.CheckConstraint(
                condition=~Q(stato__in=("EROGATO", "CHIUSO"))
                | Q(
                    erogato_il__isnull=False,
                    anno_erogazione__isnull=False,
                    centro__isnull=False,
                ),
                name="anticipo_erogato_completo",
            ),
            models.CheckConstraint(condition=Q(importo__gt=0), name="anticipo_positivo"),
            models.CheckConstraint(
                condition=Q(scalato=0) | Q(nota__isnull=False, scalato__lte=models.F("importo")),
                name="anticipo_scalato",
            ),
        )

    def __str__(self) -> str:
        return f"Anticipo n. {self.pk}"

    @property
    def numero(self) -> str:
        return str(self.pk)

    @property
    def percorso(self) -> str:
        return reverse("note_spese:anticipo", args=[self.pk])

    @property
    def corretto(self) -> bool:
        return self.importo != self.importo_richiesto

    @property
    def da_restituire(self) -> int:
        """Ciò che avanza, quando si può restituire: nota pagata, oppure nessuna nota collegata."""
        if self.stato != StatoAnticipo.EROGATO:
            return 0
        return self.importo - self.scalato

    @property
    def restituito(self) -> int:
        return self.importo - self.scalato if self.restituito_il else 0

    @transition(field=stato, source=StatoAnticipo.RICHIESTO, target=StatoAnticipo.IN_VERIFICA)
    def _prendi_in_carico(self) -> None: ...

    @transition(field=stato, source=StatoAnticipo.IN_VERIFICA, target=StatoAnticipo.RESPINTO)
    def _respingi(self) -> None: ...

    @transition(field=stato, source=StatoAnticipo.IN_VERIFICA, target=StatoAnticipo.APPROVATO)
    def _approva(self) -> None: ...

    @transition(field=stato, source=StatoAnticipo.APPROVATO, target=StatoAnticipo.IN_VERIFICA)
    def _rimanda(self) -> None: ...

    @transition(field=stato, source=StatoAnticipo.APPROVATO, target=StatoAnticipo.AUTORIZZATO)
    def _autorizza(self) -> None: ...

    @transition(field=stato, source=StatoAnticipo.AUTORIZZATO, target=StatoAnticipo.EROGATO)
    def _eroga(self) -> None: ...

    @transition(field=stato, source=StatoAnticipo.EROGATO, target=StatoAnticipo.CHIUSO)
    def _chiudi(self) -> None: ...

    @transition(
        field=stato,
        source=[StatoAnticipo.RICHIESTO, StatoAnticipo.AUTORIZZATO],
        target=StatoAnticipo.ANNULLATO,
    )
    def _annulla(self) -> None: ...


class AutorizzazioneAnticipo(Firma):
    anticipo = models.ForeignKey(Anticipo, models.PROTECT, related_name="autorizzazioni")

    class Meta(Firma.Meta):
        verbose_name = "autorizzazione di un anticipo"
        verbose_name_plural = "autorizzazioni degli anticipi"
        constraints = (
            models.UniqueConstraint(
                fields=("anticipo", "giro", "titolare"), name="firma_anticipo_per_titolare"
            ),
            models.UniqueConstraint(
                fields=("anticipo", "giro", "utente"), name="firma_anticipo_per_utente"
            ),
        )


# --- Promemoria e copie (D-25) --------------------------------------------------------------


class Promemoria(models.Model):
    """Giorno dell'ultimo promemoria mandato a un utente: così non parte mai due volte."""

    utente = models.OneToOneField(UTENTE, models.CASCADE, related_name="+")
    giorno = models.DateField(null=True, blank=True)

    class Meta:
        verbose_name = "promemoria"
        verbose_name_plural = "promemoria"

    def __str__(self) -> str:
        return f"Promemoria {self.pk}"


class CopiaDrive(models.Model):
    """Coda delle copie su Drive. La riga resta anche quando la nota non c'è più: finché la copia
    non è cancellata bisogna sapere dov'è. Non contiene nomi di persona."""

    class Stato(models.TextChoices):
        DA_FARE = "DA_FARE", "Da copiare"
        FATTA = "FATTA", "Copiata"
        DA_CANCELLARE = "DA_CANCELLARE", "Da cancellare"
        CANCELLATA = "CANCELLATA", "Cancellata"

    nota = models.OneToOneField(
        NotaSpese, models.SET_NULL, null=True, blank=True, related_name="copia_drive"
    )
    numero = models.CharField(max_length=10, unique=True)
    stato = models.CharField(max_length=15, choices=Stato, default=Stato.DA_FARE, db_index=True)
    cartella = models.CharField(max_length=100, blank=True)  # id su Drive
    file = models.JSONField(default=dict, blank=True)  # nome del file -> id su Drive
    richiesta_il = models.DateTimeField(auto_now_add=True)
    fatta_il = models.DateTimeField(null=True, blank=True)
    # Cresce a ogni nuova richiesta: un lavoro già iniziato non segna come fatta quella dopo
    versione = models.PositiveIntegerField(default=1)
    tentativi = models.PositiveSmallIntegerField(default=0)
    # Anche prenotazione: chi inizia lo sposta avanti, così nessun altro prende la stessa riga
    prossimo_tentativo = models.DateTimeField(default=timezone.now)
    errore = models.CharField(max_length=300, blank=True)

    class Meta:
        verbose_name = "copia su Drive"
        verbose_name_plural = "copie su Drive"
        ordering = ("prossimo_tentativo", "pk")

    def __str__(self) -> str:
        return f"Copia della nota {self.numero}"


class CartellaDrive(models.Model):
    """Cartelle comuni già create su Drive: anno scout, e centro di costo in quell'anno."""

    chiave = models.CharField(max_length=40, unique=True)
    id_drive = models.CharField(max_length=100)

    class Meta:
        verbose_name = "cartella su Drive"
        verbose_name_plural = "cartelle su Drive"

    def __str__(self) -> str:
        return self.chiave
