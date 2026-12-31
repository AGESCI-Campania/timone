"""Informativa sulla privacy, con le versioni (D-75).

La segreteria scrive le bozze; le pubblica solo l'amministratore, dopo l'approvazione della Regione
(V-33). Finché nessuna versione è pubblicata la pagina mostra la prima bozza, segnalata come tale.
"""

import re
from typing import Any

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from django.utils.html import escape
from django.utils.safestring import SafeString, mark_safe

from .models import VersioneInformativa
from .storico import registra

# Scritta sui dati davvero trattati: § 10 e A-08 della specifica, D-26 per i titolari
PRIMA_BOZZA = """\
## Chi tratta i dati
Per note spese, anticipi, IBAN, spostamenti, targhe, giustificativi e bilanci degli eventi il titolare è AGESCI Regione Campania, codice fiscale 80094100635.

Per l'anagrafica dei soci e i consensi il titolare è AGESCI APS nazionale: la Regione li tratta su sua delega.

[Da completare: recapiti del titolare e indirizzo a cui scrivere per i propri diritti.]

## Quali dati e perché
- Anagrafica dei capi (nome, cognome, sesso, data di nascita, codice fiscale, codice socio, gruppo, email, cellulare, censimenti e consensi), presa da BuonaStrada: serve per gli accessi, gli incarichi regionali, i rimborsi e le comunicazioni associative.
- Anagrafica di Rover e Scolte, anche minorenni dai 16 anni: serve per le comunicazioni associative.
- Liste temporanee di ragazzi e ragazze E/G, dai 14 anni: servono per le comunicazioni di un singolo evento.
- Account: email di accesso, email per gli avvisi, nome e immagine del profilo ricevuti dal login unico regionale, dispositivi che ricevono le notifiche, data dell'ultimo accesso e ruoli.
- Richieste di accesso: codice socio ed email indicati da chi le invia.
- Note spese e anticipi: importi, giustificativi, IBAN, tratte, targhe e passeggeri. Servono per i rimborsi e per gli obblighi contabili.
- Bilanci degli eventi: importi e numeri dei partecipanti, senza nomi dei ragazzi.
- Beneficiari non soci: nome, cognome, codice fiscale ed email, inseriti dalla segreteria o da loro stessi con il link ricevuto via email, per rimborsare le spese.
- Storico delle operazioni e log di accesso: servono per la sicurezza e per ricostruire chi ha fatto cosa.

[Da completare con la Regione: base giuridica di ciascun trattamento.]

## Chi vede i dati
Ogni capo vede i propri. La segreteria regionale e gli amministratori vedono quelli necessari alla gestione; gli Incaricati regionali all'Organizzazione, i Responsabili regionali e gli incaricati dei centri di costo solo quelli legati al loro compito. I dati di Rover, Scolte e ragazzi E/G li vedono solo la segreteria e gli amministratori.

Per assistenza la segreteria o un amministratore possono usare Timone al posto di un'altra persona: resta registrato chi ha agito davvero.

## A chi arrivano fuori da Timone
- Sestante, il login unico di AGESCI Campania: email e nome di chi viene invitato.
- Il servizio che spedisce le email di Timone: indirizzo e testo dei messaggi.
- I servizi di notifica dei browser (Google, Apple, Mozilla, Microsoft), solo se attivi le notifiche: il messaggio viaggia cifrato.
- OneSignal, per la newsletter: email, un identificativo ed etichette di capi, Rover e Scolte. Il servizio è negli Stati Uniti.
- Google Gruppi, per le mailing list: email di capi, Rover, Scolte e, per le liste temporanee, ragazzi E/G.
- Google Drive condiviso della Regione: copie delle note spese e dei giustificativi.
- OpenRouteService, per calcolare i chilometri: coordinate delle tratte e, per l'estero, il nome della località. Mai targhe o persone.
- Google Fonts e jsDelivr: ricevono l'indirizzo IP di chi apre le pagine, perché forniscono caratteri e fogli di stile.

[Da completare: accordi con i fornitori e garanzie per i trasferimenti fuori dall'Unione europea.]

## Per quanto tempo
- Note spese, anticipi, giustificativi, bilanci degli eventi e loro copie: 10 anni dalla fine dell'anno scout.
- Capi senza documenti contabili e IBAN nel profilo: 24 mesi dall'ultimo censimento.
- Rover e Scolte: 12 mesi dall'ultimo aggiornamento che li contiene.
- Liste temporanee E/G: un mese dopo la data di chiusura della lista.
- Statistiche della newsletter per persona, solo per i capi: 24 mesi.
- File di importazione: 30 giorni.
- Log di accesso: 12 mesi.
- Disiscrizioni dalla newsletter: finché il servizio è attivo, per non scrivere più a chi si è tolto.

## Cookie
Timone usa solo i cookie tecnici per l'accesso e la sicurezza. Nessun cookie di profilazione.

## I tuoi diritti
Puoi chiedere di vedere, correggere o cancellare i tuoi dati, limitarne l'uso, opporti, e presentare reclamo al Garante per la protezione dei dati personali. I dati anagrafici si correggono su BuonaStrada, tramite il tuo gruppo.
"""


def pubblicata() -> VersioneInformativa | None:
    return VersioneInformativa.objects.filter(pubblicata_il__isnull=False).first()


def bozza() -> VersioneInformativa | None:
    """L'ultima versione, se non è ancora pubblicata."""
    ultima = VersioneInformativa.objects.first()
    return ultima if ultima and ultima.pubblicata_il is None else None


def carica_prima_bozza() -> None:
    if not VersioneInformativa.objects.exists():
        VersioneInformativa.objects.create(testo=PRIMA_BOZZA)


@transaction.atomic
def salva_bozza(testo: str, utente: Any) -> VersioneInformativa:
    versione = bozza() or VersioneInformativa()
    versione.testo = testo.replace("\r\n", "\n").strip() + "\n"
    versione.creata_da = utente
    versione.save()
    registra("informativa.bozza", versione, utente=utente)
    return versione


@transaction.atomic
def pubblica(utente: Any) -> VersioneInformativa:
    versione = VersioneInformativa.objects.select_for_update().first()
    if versione is None or versione.pubblicata_il is not None:
        raise ValidationError("Non c'è nessuna bozza da pubblicare.")
    if "[Da completare" in versione.testo:
        raise ValidationError("La bozza contiene ancora parti «[Da completare…]».")
    versione.pubblicata_il = timezone.now()
    versione.pubblicata_da = utente
    versione.save()
    registra("informativa.pubblicata", versione, utente=utente)
    return versione


def in_html(testo: str) -> SafeString:
    """«## titolo», elenchi con «- » e paragrafi. Tutto il resto è testo semplice, mai HTML."""
    uscita: list[str] = []
    for blocco in re.split(r"\n\s*\n|\n(?=## )", testo.replace("\r\n", "\n").strip()):
        righe = [r.strip() for r in blocco.splitlines() if r.strip()]
        if righe and righe[0].startswith("## "):
            uscita.append(f"<h2>{escape(righe.pop(0)[3:])}</h2>")
        paragrafo = " ".join(str(escape(r)) for r in righe if not r.startswith("- "))
        voci = "".join(f"<li>{escape(r[2:])}</li>" for r in righe if r.startswith("- "))
        if paragrafo:
            uscita.append(f"<p>{paragrafo}</p>")
        if voci:
            uscita.append(f"<ul>{voci}</ul>")
    return mark_safe("\n".join(uscita))  # noqa: S308 - ogni parte è passata da escape
