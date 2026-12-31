# Anagrafica: guida per la segreteria

Le pagine sono nel menù «Anagrafica». Le vedono solo la segreteria e l'amministratore.

![Gli incarichi regionali e i posti vacanti](immagini/incarichi.png)

## Importare i capi da BuonaStrada

1. Da BuonaStrada scarica l'export «Ricerca Soci» in CSV. Non aprirlo e non salvarlo con Excel: il
   formato cambierebbe.
2. In «Import da BuonaStrada» carica il file e premi «Carica e vedi l'anteprima». Si apre l'anteprima: niente è ancora cambiato.
3. Controlla l'anteprima, poi «Conferma l'import» o «Annulla l'import».

Che cosa guardare nell'anteprima:

- **Diventano non attivi**: capi attivi in Timone, nelle zone presenti nel file, che nel file non ci
  sono. Se l'export non è completo (per esempio un solo gruppo), annulla. Le zone che non compaiono nel
  file non vengono toccate.
- **Zone mai viste**: se la zona esiste già con un altro nome, non confermare. Apri la zona, aggiungi il
  nome equivalente e torna all'anteprima.
- **Gruppi con nome o zona diversi**: con la conferma si aggiornano.
- **Anomalie**: le righe «Non importata» vanno corrette su BuonaStrada. Nelle altre il dato sbagliato
  (email, codice fiscale, data di nascita) resta vuoto.
- **«Restano attivi»**: se qualche riga non ha un codice socio leggibile o ha una branca sconosciuta,
  Timone non disattiva nessuno, perché quella riga potrebbe essere di chi sembra mancare.

I ragazzi non vengono mai salvati: si vede solo quante righe sono. In quel caso il file si elimina
appena confermi o annulli; altrimenti dopo 30 giorni.

Si fa un import alla volta. Ripetere lo stesso file non cambia niente. Il file di un anno passato
aggiunge solo i censimenti di quell'anno, senza toccare i dati più recenti. Se fra l'anteprima e la
conferma cambia qualcosa, Timone non importa e chiede di ricontrollare.

## Capi

Si cercano per nome, cognome o codice socio, con i filtri per zona e stato. La scheda mostra dati,
consensi, censimenti, incarichi e storico. I dati non si modificano qui: si correggono su BuonaStrada e
arrivano con l'import successivo.

## Possibili doppioni

Dopo ogni import Timone segnala i codici che potrebbero essere della stessa persona: stesso codice
fiscale, oppure stesso nome, cognome e data di nascita. Decidi tu:

- **È la stessa persona**: vale il codice con il censimento più recente; se l'anno è lo stesso, scegli
  quale. Account, incarichi e documenti passano alla persona che resta.
- **Sono persone diverse**: la coppia non viene più proposta.

Se tutte e due le persone hanno un account il collegamento si ferma: va prima tolto l'account che non
serve. Un collegamento sbagliato si annulla dalla stessa pagina: quello che è stato aggiunto dopo resta
alla persona rimasta. Se due codici non vengono segnalati, dalla scheda del capo usa «Questa persona ha
un altro codice socio?».

## Incarichi regionali

La pagina mostra chi è in carica oggi e i posti vacanti. Con «Assegna» cerchi il capo e indichi le
date; Timone propone la fine dell'anno scout.

- Responsabili regionali e Incaricati hanno un posto maschile e uno femminile.
- I settori hanno una persona sola oppure due posti: si sceglie in «Modifica i tipi di incarico».
- Membri del Comitato e capi pattuglia non hanno limiti.

Per chiudere un incarico scrivi l'ultimo giorno in cui è valido. Un incarico già iniziato non si
elimina, così resta nello storico. Se un capo diventa non attivo il suo incarico **non** si chiude da
solo: la pagina lo segnala.

## Zone e gruppi

Nascono con la conferma di un import; una zona si può aggiungere anche a mano, con «Aggiungi una zona». Se rinomini una zona, il nome di prima resta come nome
equivalente. Una zona creata due volte si può unire a quella giusta: l'unione non si annulla.

## Beneficiari esterni

Relatori, formatori di altre regioni e persone non socie. Non hanno un account: la nota spese la compila
la segreteria, oppure la persona stessa con un [link via email](verifica-note.md). Non scrivere l'IBAN nelle note.
