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

# Testo approvato da Andrea Bruno il 01/01/2027 (V-33). Si carica come bozza: la pubblica
# l'amministratore dal sito
PRIMA_BOZZA = """\
## Chi tratta i dati
Per note spese, anticipi, IBAN, spostamenti, targhe, giustificativi, bilanci degli eventi, account e sicurezza di Timone il titolare è AGESCI Regione Campania, codice fiscale 80094100635, Strettola Sant'Anna alle Paludi 140, 80142 Napoli, telefono 081 457721, email segreg@campania.agesci.it.

Per l'anagrafica dei soci e i consensi il titolare è AGESCI APS, Piazza Pasquale Paoli 18, Roma: la Regione li tratta su sua delega.

Per domande sui tuoi dati e per esercitare i tuoi diritti scrivi alla segreteria regionale, all'indirizzo qui sopra.

## Da dove arrivano i dati
- Dall'associazione: l'anagrafica dei soci arriva dagli elenchi di BuonaStrada, gli eventi da BuonaCaccia.
- Da te: richieste di accesso, profilo, IBAN, note spese, anticipi e bilanci.
- Da altri: chi compila una nota spese scrive il nome dei passeggeri e allega giustificativi che possono nominare altre persone; un capocampo può indicare chi lo aiuta nel bilancio.
- Dalla segreteria: i dati delle persone non socie da rimborsare e gli elenchi dei ragazzi e delle ragazze per le comunicazioni di un evento.
- Da Sestante, il login unico di AGESCI Campania: email, nome, immagine del profilo e gruppi.

## Quali dati, perché e su quale base
- Anagrafica dei capi (nome, cognome, sesso, data di nascita, codice fiscale, codice socio, gruppo, email, cellulare, censimenti e consensi): serve per accessi, incarichi regionali, rimborsi e comunicazioni associative. Base: rapporto associativo.
- Anagrafica di Rover e Scolte dai 16 anni, anche minorenni (nome, cognome, sesso, data di nascita, codice socio, gruppo, email): serve solo per le comunicazioni associative. Base: rapporto associativo e consenso dato con il censimento.
- Liste temporanee di ragazze e ragazzi E/G dai 14 anni (nome, cognome, sesso, codice socio, squadriglia, reparto, gruppo, zona, email): servono solo per le comunicazioni di un evento. Base: rapporto associativo e consenso dato con il censimento.
- Note spese e anticipi (importi, giustificativi, IBAN, tratte, targhe, nomi dei passeggeri): servono per rimborsare e per tenere la contabilità. Base: richiesta di rimborso e obblighi di legge.
- Persone non socie da rimborsare (nome, cognome, codice fiscale, email, IBAN e spese): stessi scopi e stessa base.
- Bilanci degli eventi: importi e numero dei partecipanti, mai i nomi dei ragazzi. Base: obblighi contabili.
- Account (email di accesso e per gli avvisi, nome, immagine, ruoli, dispositivi che ricevono le notifiche) e richieste di accesso: servono per usare Timone. Base: la tua richiesta di usare il servizio.
- Storico delle operazioni, accessi e indirizzi IP: servono per la sicurezza e per ricostruire chi ha fatto cosa. Base: interesse legittimo della Regione a proteggere dati e denaro dell'associazione.

L'appartenenza all'associazione può far pensare a convinzioni religiose. Per questo questi dati si usano solo per le attività associative e non si diffondono.

## Se non dai i dati
Senza IBAN, spese e giustificativi non possiamo rimborsarti. Senza email non puoi accedere. Cellulare, notifiche e immagine non sono necessari. Puoi toglierti dalla newsletter in ogni momento, senza conseguenze.

Timone non prende decisioni automatiche su di te: note, anticipi e richieste li decide sempre una persona.

## Chi vede i dati
Ogni capo vede i propri. La segreteria regionale e gli amministratori vedono quelli necessari alla gestione. Gli Incaricati regionali all'Organizzazione, i Responsabili regionali e gli incaricati dei centri di costo vedono solo quelli legati al loro compito. I dati di Rover, Scolte e ragazzi E/G li vedono solo la segreteria e gli amministratori.

Per assistenza la segreteria o un amministratore possono usare Timone al posto di un'altra persona: resta registrato chi ha agito davvero.

## A chi arrivano fuori da Timone
- Il fornitore del server su cui gira Timone: conserva tutti i dati, in forma tecnica.
- Sestante, il login unico di AGESCI Campania: email e nome di chi viene invitato.
- Il servizio che spedisce le email di Timone: indirizzo e testo dei messaggi.
- I servizi di notifica dei browser (Google, Apple, Mozilla, Microsoft), solo se attivi le notifiche: il messaggio viaggia cifrato.
- OneSignal, per la newsletter: email, un identificativo casuale, zona, gruppo, branca, anno di censimento e, per i capi, l'incarico regionale.
- Google Gruppi, per le mailing list: email di capi, Rover, Scolte e, per le liste temporanee, ragazzi E/G.
- Google Drive della Regione: copie delle note spese e dei giustificativi.
- OpenRouteService, per calcolare i chilometri: coordinate delle tratte e, per l'estero, il nome della località. Mai targhe o persone.
- Google Fonts e jsDelivr: ricevono l'indirizzo IP di chi apre le pagine, perché forniscono caratteri e fogli di stile.
- Banca, consulenti e autorità, quando serve per pagare o lo chiede la legge.

Google, Apple, Microsoft, Mozilla e OneSignal possono trattare dati negli Stati Uniti. Il trasferimento avviene con le garanzie previste dalle regole europee: la decisione di adeguatezza per le aziende aderenti al Data Privacy Framework oppure le clausole contrattuali standard. Puoi chiederne copia alla segreteria.

Fornitori e garanzie:
- Aruba S.p.A. (Italia): server e copie di sicurezza. È responsabile del trattamento in base alle condizioni del servizio.
- Google Workspace for Nonprofits: Gmail per le email, Gruppi per le mailing list, Drive per le copie di note spese e giustificativi. Google è responsabile del trattamento in base al proprio accordo sui dati. Garanzie per i trasferimenti fuori dall'Unione europea: decisione di adeguatezza o clausole contrattuali standard.
- OneSignal, Inc. (Stati Uniti): newsletter. I dati sono conservati nei Paesi Bassi e possono essere trattati anche negli Stati Uniti. È responsabile del trattamento in base al proprio accordo sui dati. Garanzie: Data Privacy Framework e clausole contrattuali standard.
- HeiGIT gGmbH (Germania): OpenRouteService, per il calcolo dei chilometri. Riceve solo le coordinate delle tratte e, per l'estero, il nome della località. Non riceve nomi né targhe.
- Google (Google Fonts) e Volentio JSD Limited (Regno Unito, jsDelivr): caratteri e fogli di stile. Ricevono l'indirizzo IP di chi apre le pagine.
- Google, Apple, Mozilla e Microsoft: notifiche del browser, solo per chi le attiva. Il messaggio viaggia cifrato.

## Newsletter: aperture e clic
Per i capi vediamo se un messaggio è stato consegnato, aperto o cliccato. Serve a capire quali comunicazioni sono utili. Lo vedono solo la segreteria e gli amministratori, per 24 mesi. Per Rover e Scolte salviamo solo i totali.

La newsletter si basa sul consenso dato con il censimento. All'iscrizione ricevi un'email di benvenuto e puoi toglierti in ogni momento.

## Per quanto tempo
- Note spese, anticipi, giustificativi, bilanci degli eventi e loro copie: 10 anni dalla fine dell'anno scout.
- Capi senza documenti contabili: 24 mesi dalla fine dell'ultimo anno di censimento, poi i dati diventano anonimi.
- IBAN nel profilo: 24 mesi dall'ultimo censimento o, per chi non è socio, dall'ultima richiesta.
- Persone non socie senza più note né anticipi: 24 mesi dall'ultima modifica.
- Rover e Scolte: 12 mesi dall'ultimo aggiornamento che li contiene.
- Liste temporanee E/G: un mese dopo la data di chiusura della lista.
- File di importazione: 30 giorni.
- Registro degli accessi: 12 mesi.
- Copie di sicurezza: 14 giorni. Un dato cancellato può restarci fino a quel momento.
- Disiscrizioni dalla newsletter: finché il servizio è attivo, in forma non leggibile quando gli altri dati scadono, per non scrivere più a chi si è tolto.
- Richieste di accesso: 12 mesi dalla decisione.
- Account di chi non è un capo, per esempio di chi lascia la segreteria: 24 mesi dall'ultimo accesso, poi diventa anonimo.
- Storico delle operazioni: 10 anni dalla fine dell'anno scout; quello di note spese, anticipi e bilanci dura quanto il documento.
- Log tecnici del server, con gli indirizzi IP: si cancellano da soli quando raggiungono una dimensione massima e quando Timone viene aggiornato.

## Cookie
Timone usa solo i cookie tecnici per l'accesso e la sicurezza. Nessun cookie di profilazione.

## I tuoi diritti
Puoi chiedere di vedere, correggere o cancellare i tuoi dati, limitarne l'uso, averne una copia in formato elettronico, opporti e revocare un consenso. Rispondiamo entro un mese. I dati anagrafici si correggono su BuonaStrada, tramite il tuo gruppo. Per i minorenni può scrivere anche chi ne ha la responsabilità genitoriale.

Le spese rimborsate non si possono cancellare prima dei 10 anni previsti per la contabilità.

Se pensi che i tuoi dati siano trattati in modo sbagliato puoi presentare reclamo al Garante per la protezione dei dati personali, www.garanteprivacy.it.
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
