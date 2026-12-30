"""Mailing list su Google Gruppi (D-57…D-61, D-71…D-73). Si scrivono solo dai servizi.

`__str__` non contiene mai indirizzi o nomi di persone: può finire in un log.
"""

from django.db import models
from django.db.models import Q
from django.utils import timezone

from timone.anagrafica.models import Sesso


class MailingList(models.Model):
    """Una lista e il suo gruppo Google. Spenta, il gruppo resta su Google com'è.

    I membri vengono da un pubblico, oppure dal file della segreteria per le liste temporanee E/G,
    che hanno un evento e una data di chiusura.
    """

    class Profilo(models.TextChoices):
        AVVISI = "AVVISI", "Avvisi"
        DISCUSSIONE = "DISCUSSIONE", "Discussione"

    nome = models.CharField(max_length=70, unique=True)
    indirizzo = models.EmailField(unique=True)
    profilo = models.CharField(max_length=12, choices=Profilo, default=Profilo.AVVISI)
    # Vero: il gruppo esisteva già su Google e la segreteria l'ha collegato
    adottata = models.BooleanField(default=False)
    pubblico = models.ForeignKey(
        "pubblici.Pubblico",
        models.PROTECT,
        null=True,
        blank=True,
        related_name="mailing_list",
    )

    # Liste temporanee E/G (D-72)
    evento = models.ForeignKey(
        "eventi.Evento", models.PROTECT, null=True, blank=True, related_name="mailing_list"
    )
    data_chiusura = models.DateField("data di chiusura", null=True, blank=True)
    scadenza_avvisata_il = models.DateTimeField(null=True, blank=True)
    # Da quando la distruzione è cominciata: la lista non si aggiorna e non si riaccende più
    in_distruzione_dal = models.DateTimeField(null=True, blank=True)

    accesa = models.BooleanField(default=False)
    accesa_il = models.DateTimeField(null=True, blank=True)
    creata_da = models.ForeignKey(
        "accounts.User", models.SET_NULL, null=True, blank=True, related_name="+"
    )
    creata_il = models.DateTimeField(auto_now_add=True)

    # Il gruppo su Google. `segno` si salva prima di crearlo e finisce nella sua descrizione: se la
    # risposta di Google si perde, riconosce il gruppo come proprio
    gruppo_id = models.CharField(max_length=100, blank=True)
    segno = models.CharField(max_length=32, blank=True)
    # Per un gruppo adottato è vero solo con la conferma esplicita (D-60)
    gestisce_impostazioni = models.BooleanField(default=True)
    impostazioni_applicate_il = models.DateTimeField(null=True, blank=True)

    # Aggiornamenti
    in_attesa_dal = models.DateTimeField(null=True, blank=True)  # lavoro da fare
    riprova_dal = models.DateTimeField(null=True, blank=True)  # dopo un errore, non prima di
    ultimo_giro_il = models.DateTimeField(null=True, blank=True)  # inizio dell'ultimo concluso
    aggiornata_il = models.DateTimeField(null=True, blank=True)
    controllata_il = models.DateField(null=True, blank=True)  # ultimo controllo della notte
    problema = models.CharField(max_length=300, blank=True)
    da_riconfermare = models.BooleanField(default=False)
    conferma = models.JSONField(null=True, blank=True)  # id di Google visti nell'anteprima
    avvisata_il = models.DateTimeField(null=True, blank=True)  # un solo avviso per ogni blocco

    class Meta:
        verbose_name = "mailing list"
        verbose_name_plural = "mailing list"
        ordering = ("nome",)
        constraints = (
            models.CheckConstraint(
                condition=Q(pubblico__isnull=False, evento__isnull=True, data_chiusura__isnull=True)
                | Q(
                    pubblico__isnull=True,
                    evento__isnull=False,
                    data_chiusura__isnull=False,
                    adottata=False,
                    profilo="AVVISI",
                ),
                name="lista_pubblico_o_temporanea",
            ),
        )

    def __str__(self) -> str:
        return self.nome

    @property
    def temporanea(self) -> bool:
        """Lista E/G legata a un evento."""
        return self.evento_id is not None

    @property
    def minori(self) -> bool:
        return self.temporanea or (self.pubblico is not None and self.pubblico.minori)

    @property
    def scaduta(self) -> bool:
        return self.data_chiusura is not None and self.data_chiusura <= timezone.localdate()

    @property
    def mai_accesa(self) -> bool:
        """Su Google non c'è nulla di suo, nemmeno per una risposta andata persa."""
        return not self.accesa and not self.gruppo_id and not self.segno


class Iscritto(models.Model):
    """Un indirizzo gestito da Timone: messo da lui, o preso in gestione adottando il gruppo.

    Chi è su Google ma non qui l'ha aggiunto qualcuno a mano, e non si tocca (D-61).
    """

    lista = models.ForeignKey(MailingList, models.CASCADE, related_name="iscritti")
    indirizzo = models.EmailField()
    google_id = models.CharField(max_length=100, blank=True)  # arriva dopo per gli esterni
    rifiutato = models.BooleanField(default=False)
    in_uscita = models.BooleanField(default=False)  # lo sta togliendo Timone
    aggiunto_il = models.DateTimeField(default=timezone.now)

    class Meta:
        verbose_name = "iscritto"
        verbose_name_plural = "iscritti"
        ordering = ("pk",)
        constraints = (
            models.UniqueConstraint(fields=("lista", "indirizzo"), name="iscritto_unico"),
        )

    def __str__(self) -> str:
        return f"Iscritto {self.pk}"


class RagazzoInLista(models.Model):
    """Esploratore o Guida di una lista temporanea, dal file della segreteria (D-72).

    A Google va solo l'email. Si distrugge con la lista.
    """

    lista = models.ForeignKey(MailingList, models.CASCADE, related_name="ragazzi")
    email = models.EmailField()
    codice_socio = models.CharField(max_length=12)
    nome = models.CharField(max_length=100)
    cognome = models.CharField(max_length=100)
    sesso = models.CharField(max_length=1, choices=Sesso)
    reparto = models.CharField(max_length=100)
    gruppo = models.CharField(max_length=100)
    zona = models.CharField(max_length=100)
    squadriglia = models.CharField(max_length=100, blank=True)

    class Meta:
        verbose_name = "Esploratore o Guida"
        verbose_name_plural = "Esploratori e Guide"
        ordering = ("cognome", "nome", "pk")
        constraints = (
            models.UniqueConstraint(fields=("lista", "codice_socio"), name="ragazzo_unico"),
        )

    def __str__(self) -> str:
        return f"Esploratore o Guida {self.pk}"

    @property
    def nome_completo(self) -> str:
        return f"{self.nome} {self.cognome}"


class FileRagazzi(models.Model):
    """Il file compilato dalla segreteria: in anteprima, poi confermato. Uno solo per stato."""

    lista = models.ForeignKey(MailingList, models.CASCADE, related_name="file")
    file = models.FileField(upload_to="mailing_list/")
    caricato_il = models.DateTimeField(auto_now_add=True)
    caricato_da = models.ForeignKey("accounts.User", models.SET_NULL, null=True, related_name="+")
    confermato_il = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "file di Esploratori e Guide"
        verbose_name_plural = "file di Esploratori e Guide"
        ordering = ("-caricato_il",)

    def __str__(self) -> str:
        return f"File {self.pk}"


class Escluso(models.Model):
    """Chi non va più messo in una lista: uscito da solo, o escluso dalla segreteria (D-61).

    Vale per la persona, anche se cambia email, e per l'indirizzo, di cui resta solo un'impronta.
    Riammesso, la riga resta.
    """

    class Motivo(models.TextChoices):
        USCITO = "USCITO", "Uscito da solo"
        SEGRETERIA = "SEGRETERIA", "Escluso dalla segreteria"

    lista = models.ForeignKey(MailingList, models.CASCADE, related_name="esclusi")
    impronta = models.CharField(max_length=64)
    motivo = models.CharField(max_length=10, choices=Motivo)
    capo = models.ForeignKey(
        "anagrafica.Capo", models.SET_NULL, null=True, blank=True, related_name="+"
    )
    giovane = models.ForeignKey(
        "pubblici.SocioGiovane", models.SET_NULL, null=True, blank=True, related_name="+"
    )
    ragazzo = models.ForeignKey(
        RagazzoInLista, models.SET_NULL, null=True, blank=True, related_name="+"
    )
    escluso_da = models.ForeignKey(
        "accounts.User", models.SET_NULL, null=True, blank=True, related_name="+"
    )
    escluso_il = models.DateTimeField(auto_now_add=True)
    riammesso_da = models.ForeignKey(
        "accounts.User", models.SET_NULL, null=True, blank=True, related_name="+"
    )
    riammesso_il = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "escluso"
        verbose_name_plural = "esclusi"
        ordering = ("-escluso_il", "-pk")
        indexes = (models.Index(fields=("lista", "impronta"), name="escluso_impronta"),)

    def __str__(self) -> str:
        return f"Escluso {self.pk}"

    @property
    def persona(self) -> str:
        """Solo per le pagine della segreteria."""
        chi = self.capo or self.giovane or self.ragazzo
        return chi.nome_completo if chi else "Persona non più in archivio"


class Esito(models.Model):
    """Com'è andato un aggiornamento: solo numeri, mai indirizzi."""

    lista = models.ForeignKey(MailingList, models.CASCADE, related_name="esiti")
    quando = models.DateTimeField(default=timezone.now)
    entrati = models.PositiveIntegerField(default=0)
    usciti = models.PositiveIntegerField(default=0)
    usciti_da_soli = models.PositiveIntegerField(default=0)
    rifiutati = models.PositiveIntegerField(default=0)
    riuscito = models.BooleanField(default=False)
    messaggio = models.CharField(max_length=300, blank=True)

    class Meta:
        verbose_name = "esito di un aggiornamento"
        verbose_name_plural = "esiti degli aggiornamenti"
        ordering = ("-quando", "-pk")

    def __str__(self) -> str:
        return f"{self.lista}: {self.quando:%d/%m/%Y %H:%M}"


class ListaDistrutta(models.Model):
    """Il registro che resta di una lista temporanea: nessun dato personale (D-72)."""

    nome = models.CharField(max_length=70)
    evento = models.CharField(max_length=200)
    creata_il = models.DateTimeField()
    data_chiusura = models.DateField()
    membri = models.PositiveIntegerField()
    distrutta_il = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "lista distrutta"
        verbose_name_plural = "liste distrutte"
        ordering = ("-distrutta_il",)

    def __str__(self) -> str:
        return self.nome


class Turno(models.Model):
    """Riga unica: un solo aggiornamento alla volta fra processi e container (D-61).

    Scaduta la prenotazione, per esempio perché un processo è morto, un altro prende il posto.
    """

    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    preso_da = models.CharField(max_length=32, blank=True)
    fino_al = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "turno degli aggiornamenti"
        verbose_name_plural = "turno degli aggiornamenti"
        constraints = (models.CheckConstraint(condition=Q(id=1), name="turno_riga_unica"),)

    def __str__(self) -> str:
        return "Turno degli aggiornamenti"
