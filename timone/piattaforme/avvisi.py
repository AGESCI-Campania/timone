"""Email a tecnici e amministratori (D-81): riepilogo il sabato mattina, subito se manca un backup.

Come nei promemoria delle note, prima si scrive che l'avviso è partito e poi parte: se lo scheduler
si ferma a metà se ne può perdere uno, mai mandarne due.
"""

from django.conf import settings
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from timone.accounts.models import Ruolo, User
from timone.core.notifiche import Avviso, avvisa
from timone.core.testi import ModelloTesto, Variabile

from .models import Controllo, SenzaAvvisi
from .quadro import Quadro, componi

SABATO = 5
DALLE_ORE = 8

MODELLI = (
    ModelloTesto(
        "piattaforme_riepilogo",
        "Stato delle piattaforme: riepilogo del sabato",
        "Piattaforme: cosa c'è di nuovo da aggiornare",
        "Ciao {nome},\n\nquesta settimana c'è di nuovo:\n\n{elenco}",
        {"elenco": Variabile("Novità", "- Plancia: nginx 1.30.9", obbligatoria=True)},
    ),
    ModelloTesto(
        "piattaforme_backup",
        "Stato delle piattaforme: backup mancante",
        "Manca il backup di {piattaforma}",
        "Ciao {nome},\n\nl'ultimo backup di {piattaforma} è del {ultimo}. Controlla il server.",
        {
            "piattaforma": Variabile("Piattaforma", "Tana", obbligatoria=True),
            "ultimo": Variabile("Data dell'ultimo backup", "30/12/2026 04:00"),
        },
    ),
)


def destinatari() -> list[User]:
    tipi = (Ruolo.Tipo.TECNICO, Ruolo.Tipo.ADMIN)
    utenti = Ruolo.objects.attivi().filter(tipo__in=tipi).values("utente")
    return list(
        User.objects.filter(pk__in=utenti, is_active=True)
        .exclude(pk__in=SenzaAvvisi.objects.values("utente"))
        .select_related("capo")
    )


def _backup(riga: Controllo, quadro: Quadro) -> None:
    gia = {}
    for r in quadro.righe:
        quando = r.installata.backup_del
        if not r.backup_vecchio or quando is None:
            continue
        gia[r.piattaforma.codice] = quando.isoformat()
        if riga.backup_segnalati.get(r.piattaforma.codice) == quando.isoformat():
            continue
        ultimo = f"{timezone.localtime(quando):%d/%m/%Y %H:%M}"
        avvisa(
            destinatari(),
            Avviso(
                f"Manca il backup di {r.piattaforma.nome}",
                f"L'ultimo è del {ultimo}.",
                url=reverse("piattaforme:dettaglio", args=[r.piattaforma.codice]),
                modello="piattaforme_backup",
                valori={"piattaforma": r.piattaforma.nome, "ultimo": ultimo},
            ),
        )
    riga.backup_segnalati = gia


def _riepilogo(riga: Controllo, quadro: Quadro) -> None:
    adesso = timezone.localtime()
    if adesso.weekday() != SABATO or adesso.hour < DALLE_ORE or riga.riepilogo_del == adesso.date():
        return
    aperte = {
        f"{r.piattaforma.codice}:{v.codice}:{v.ultima}": f"- {r.piattaforma.nome}: {v.nome} {v.ultima}"
        for r in quadro.righe
        for v in r.aperte
    }
    if quadro.lettura.fresca:
        for r in quadro.righe:
            if r.piattaforma.sul_server and r.installata.backup_del is None:
                aperte[f"{r.piattaforma.codice}:backup"] = (
                    f"- {r.piattaforma.nome}: la data dell'ultimo backup non si legge."
                )
    nuove = [testo for chiave, testo in aperte.items() if chiave not in riga.segnalate]
    if quadro.lettura.fresca:
        # Ciò che non è più aperto si dimentica: se torna, per esempio dopo un rinvio, è una novità
        riga.segnalate = list(aperte)
    else:
        riga.segnalate = sorted({*riga.segnalate, *aperte})
        nuove.append("- Il server non manda più lo stato delle piattaforme: va controllato.")
    riga.riepilogo_del = adesso.date()
    if nuove:
        avvisa(
            destinatari(),
            Avviso(
                "Piattaforme: cosa c'è di nuovo",
                f"Novità da guardare: {len(nuove)}.",
                url=reverse("piattaforme:quadro"),
                modello="piattaforme_riepilogo",
                valori={"elenco": "\n".join(nuove)},
            ),
        )


@transaction.atomic
def giro() -> None:
    """Dallo scheduler, a ogni giro."""
    if not settings.AGGIORNAMENTI_CONTROLLO_RELEASE:
        return
    Controllo.objects.get_or_create(pk=1)
    riga = Controllo.objects.select_for_update().get(pk=1)
    quadro = componi()
    _backup(riga, quadro)
    _riepilogo(riga, quadro)
    riga.save(update_fields=["backup_segnalati", "segnalate", "riepilogo_del"])
