"""Import degli eventi da xlsx (D-41): lettura, analisi e conferma.

`leggi` è una funzione pura sul file; `analizza` confronta le righe con il database senza modificarlo;
`conferma` ripete l'analisi nella stessa transazione della scrittura. Nessuna riga si scarta: se una
sola ha un'anomalia non si importa nulla.
"""

import datetime
import hashlib
import io
import re
import zipfile
from collections import Counter
from dataclasses import dataclass, field
from typing import IO, Any

from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.utils import timezone
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

from timone.accounts.models import User
from timone.anagrafica.models import Capo
from timone.core.file_privati import elimina_file_dopo
from timone.core.storico import registra

from . import buonacaccia
from .models import Evento, ImportEventi
from .services import Persona, RegolaViolata, _solo_segreteria, aggiorna_campi, imposta_capicampo

COLONNE = {
    "titolo": "Titolo evento",
    "codice": "Codice BuonaCaccia",
    "link": "Link all'evento su BuonaCaccia",
    "socio_1": "Codice socio capocampo 1",
    "email_1": "Email capocampo 1",
    "socio_2": "Codice socio capocampo 2",
    "email_2": "Email capocampo 2",
    "scadenza_preventivo": "Scadenza preventivo",
    "scadenza_consuntivo": "Scadenza consuntivo",
}
FACOLTATIVE = {"codice", "link", "socio_2", "email_2"}
BYTE_MASSIMI = 5 * 1024 * 1024
BYTE_APERTI_MASSIMI = 50 * 1024 * 1024
RIGHE_MASSIME = 2000


class FileNonValido(Exception):
    """Il file non si può leggere. Il messaggio è per l'utente."""


@dataclass
class Riga:
    numero: int
    titolo: str = ""
    codice: str = ""
    link: str = ""
    socio_1: str = ""
    email_1: str = ""
    socio_2: str = ""
    email_2: str = ""
    scadenza_preventivo: datetime.date | None = None
    scadenza_consuntivo: datetime.date | None = None
    anomalie: list[str] = field(default_factory=list)


@dataclass
class PersonaFile:
    codice_socio: str
    email: str
    capo: Capo | None = None
    ha_account: bool = False


@dataclass
class Anteprima:
    riga: Riga
    persone: list[PersonaFile]
    evento: Evento | None = None  # quello che si aggiorna; None = evento nuovo
    anomalie: list[str] = field(default_factory=list)
    avvisi: list[str] = field(default_factory=list)


def _chiave(testo: Any) -> str:
    return re.sub(r"\s+", " ", str(testo or "").replace("’", "'")).strip().lower()


def _testo(valore: Any) -> str:
    if valore is None:
        return ""
    if isinstance(valore, float) and valore.is_integer():
        valore = int(valore)
    return re.sub(r"\s+", " ", str(valore)).strip()


def _data(valore: Any) -> datetime.date | None:
    """Data di Excel oppure testo gg/mm/aaaa. ValueError se non è una data."""
    if valore is None or valore == "":
        return None
    if isinstance(valore, datetime.datetime):
        return valore.date()
    if isinstance(valore, datetime.date):
        return valore
    return datetime.datetime.strptime(str(valore).strip(), "%d/%m/%Y").date()


def leggi(file: IO[bytes]) -> list[Riga]:
    contenuto = file.read(BYTE_MASSIMI + 1)
    if len(contenuto) > BYTE_MASSIMI:
        raise FileNonValido("Il file è troppo grande.")
    try:
        with zipfile.ZipFile(io.BytesIO(contenuto)) as archivio:
            if sum(voce.file_size for voce in archivio.infolist()) > BYTE_APERTI_MASSIMI:
                raise FileNonValido("Il file è troppo grande.")
        foglio = load_workbook(io.BytesIO(contenuto), read_only=True, data_only=True).worksheets[0]
        # Il file può dichiarare dimensioni sbagliate: si leggono le righe che ci sono davvero
        foglio.reset_dimensions()
        righe = []
        for n, celle in enumerate(foglio.iter_rows(values_only=True), start=1):
            if any(c not in (None, "") for c in celle):
                righe.append((n, celle))
            if len(righe) > RIGHE_MASSIME + 1:
                raise FileNonValido(f"Il file ha più di {RIGHE_MASSIME} righe.")
    except FileNonValido:
        raise
    except Exception:  # openpyxl solleva eccezioni di ogni genere sui file rovinati
        raise FileNonValido("Il file non è un Excel (.xlsx) leggibile.") from None
    if not righe:
        raise FileNonValido("Il file è vuoto.")
    intestazioni = [_chiave(c) for c in righe[0][1]]
    attese = {campo: _chiave(nome) for campo, nome in COLONNE.items()}
    mancanti = [
        COLONNE[c] for c, k in attese.items() if c not in FACOLTATIVE and k not in intestazioni
    ]
    if mancanti:
        raise FileNonValido("Nel file mancano le colonne: " + ", ".join(mancanti) + ".")
    ignote = [c for c in intestazioni if c and c not in attese.values()]
    if ignote:
        raise FileNonValido("Nel file ci sono colonne sconosciute: " + ", ".join(ignote) + ".")
    if doppie := [c for c, volte in Counter(intestazioni).items() if c and volte > 1]:
        raise FileNonValido("Nel file ci sono colonne ripetute: " + ", ".join(doppie) + ".")
    if len(righe) == 1:
        raise FileNonValido("Il file non contiene eventi.")
    posizioni = {campo: intestazioni.index(k) for campo, k in attese.items() if k in intestazioni}
    return [_riga(n, celle, posizioni) for n, celle in righe[1:]]


def _riga(numero: int, celle: tuple[Any, ...], posizioni: dict[str, int]) -> Riga:
    riga = Riga(numero)
    for campo, posto in posizioni.items():
        valore = celle[posto] if posto < len(celle) else None
        if campo.startswith("scadenza"):
            try:
                setattr(riga, campo, _data(valore))
            except ValueError:
                riga.anomalie.append(f"{COLONNE[campo]}: la data va scritta come 31/12/2026.")
                continue
        else:
            setattr(riga, campo, _testo(valore))
        if campo not in FACOLTATIVE and not getattr(riga, campo):
            riga.anomalie.append(f"Manca: {COLONNE[campo]}.")
    if len(riga.titolo) > 200:
        riga.anomalie.append("Il titolo supera i 200 caratteri.")
    if riga.socio_2 and not riga.email_2:
        riga.anomalie.append(f"Manca: {COLONNE['email_2']}.")
    if riga.email_2 and not riga.socio_2:
        riga.anomalie.append(f"Manca: {COLONNE['socio_2']}.")
    if riga.socio_1 and riga.socio_1 == riga.socio_2:
        riga.anomalie.append("I due capicampo sono la stessa persona.")
    for email in filter(None, (riga.email_1, riga.email_2)):
        try:
            validate_email(email)
        except ValidationError:
            riga.anomalie.append(f"Email non valida: {email}")
    if (
        riga.scadenza_preventivo
        and riga.scadenza_consuntivo
        and riga.scadenza_consuntivo <= riga.scadenza_preventivo
    ):
        riga.anomalie.append(
            "La scadenza del consuntivo deve essere successiva a quella del preventivo."
        )
    try:
        riga.codice = buonacaccia.concilia(riga.codice, riga.link)
    except ValueError as errore:
        riga.anomalie.append(str(errore))
    return riga


def analizza(righe: list[Riga]) -> list[Anteprima]:
    codici_soci = {c for r in righe for c in (r.socio_1, r.socio_2) if c}
    capi = {
        codice.codice: capo
        for capo in Capo.objects.filter(codici__codice__in=codici_soci)
        .select_related("utente", "codice_valido")
        .prefetch_related("codici")
        for codice in capo.codici.all()
    }
    eventi = {
        e.codice_buonacaccia: e
        for e in Evento.objects.correnti()  # type: ignore[attr-defined]
        .filter(codice_buonacaccia__in={r.codice for r in righe if r.codice})
        .prefetch_related("capicampo__capo")
    }
    emails = {e.lower() for r in righe for e in (r.email_1, r.email_2) if e}
    account = {u.email.lower(): u for u in User.objects.filter(email__in=emails)}
    titoli_presenti = {
        t.lower()
        for t in Evento.objects.correnti().values_list("titolo", flat=True)  # type: ignore[attr-defined]
    }
    volte_codice = Counter(r.codice for r in righe if r.codice)
    volte_titolo = Counter(r.titolo.lower() for r in righe if not r.codice)
    # Email che questo file assegnerebbe a più capi, o più email per lo stesso capo
    email_capi: dict[str, set[int]] = {}
    capo_emails: dict[int, set[str]] = {}

    risultato = []
    for riga in righe:
        voce = Anteprima(riga, [], eventi.get(riga.codice), list(riga.anomalie))
        for codice, email in ((riga.socio_1, riga.email_1), (riga.socio_2, riga.email_2)):
            if not codice:
                continue
            capo = capi.get(codice)
            persona = PersonaFile(codice, email, capo, bool(capo and hasattr(capo, "utente")))
            voce.persone.append(persona)
            if capo is None or capo.anonimizzato_il:
                voce.anomalie.append(f"Codice socio {codice} non presente in anagrafica.")
                continue
            if not capo.attivo:
                voce.avvisi.append(f"{capo.nome_completo} non risulta tra i capi attivi.")
            if persona.ha_account or not email:
                continue
            altro = account.get(email.lower())
            if altro and (altro.is_superuser or altro.capo_id):
                voce.anomalie.append(f"L'email {email} è già dell'account di un'altra persona.")
            if email.lower() != capo.email.lower():
                voce.avvisi.append(
                    f"L'email di {capo.nome_completo} è diversa da quella di BuonaStrada."
                )
            email_capi.setdefault(email.lower(), set()).add(capo.pk)
            capo_emails.setdefault(capo.pk, set()).add(email.lower())
        trovati = [p.capo.pk for p in voce.persone if p.capo]
        if len(trovati) == 2 and trovati[0] == trovati[1] and riga.socio_1 != riga.socio_2:
            voce.anomalie.append("I due capicampo sono la stessa persona.")
        if riga.codice and volte_codice[riga.codice] > 1:
            voce.anomalie.append("Lo stesso evento di BuonaCaccia compare più volte nel file.")
        if not riga.codice and riga.titolo:
            if riga.titolo.lower() in titoli_presenti:
                voce.avvisi.append("Esiste già un evento con questo titolo: ne nascerà un altro.")
            if volte_titolo[riga.titolo.lower()] > 1:
                voce.avvisi.append("Il titolo compare più volte nel file.")
        if voce.evento:
            _confronta(voce, trovati)
        risultato.append(voce)
    for voce in risultato:
        for persona in voce.persone:
            if persona.capo is None or persona.ha_account or not persona.email:
                continue
            if len(email_capi.get(persona.email.lower(), ())) > 1:
                voce.anomalie.append(f"L'email {persona.email} è indicata per persone diverse.")
            if len(capo_emails.get(persona.capo.pk, ())) > 1:
                voce.anomalie.append(
                    f"{persona.capo.nome_completo} compare nel file con email diverse."
                )
    return risultato


def _confronta(voce: Anteprima, nuovi: list[int]) -> None:
    """Dice che cosa cambia nei capicampo dell'evento che si aggiorna."""
    evento = voce.evento
    assert evento is not None
    attuali = [c for c in evento.capicampo.all() if c.tolto_il is None]
    altri = [c for c in attuali if c.capo_id not in nuovi]
    if not voce.riga.socio_2 and len(altri) == len(attuali) == 2:
        voce.anomalie.append(
            "L'evento ha già due capicampo, diversi da quello del file: indica anche il secondo."
        )
        return
    for capocampo in altri:
        if voce.riga.socio_2 or len(attuali) == 1:
            voce.avvisi.append(f"{capocampo.capo.nome_completo} non sarà più capocampo.")
        else:
            voce.avvisi.append(f"{capocampo.capo.nome_completo} resta capocampo.")


def impronta(voci: list[Anteprima]) -> str:
    """Cambia se cambia quello che l'anteprima ha mostrato: la conferma vale solo per quello."""
    dati = [
        (
            v.riga,
            v.evento.pk if v.evento else None,
            [(p.capo.pk if p.capo else None, p.ha_account) for p in v.persone],
            v.anomalie,
            v.avvisi,
        )
        for v in voci
    ]
    return hashlib.sha256(repr(dati).encode()).hexdigest()


def _blocca(caricato: ImportEventi) -> ImportEventi:
    caricato = ImportEventi.objects.select_for_update().get(pk=caricato.pk)
    if caricato.stato != ImportEventi.Stato.ANTEPRIMA:
        raise RegolaViolata("Questo file è già stato confermato o annullato.")
    return caricato


@transaction.atomic
def conferma(caricato: ImportEventi, impronta_vista: str, *, utente: Any) -> dict[str, int]:
    _solo_segreteria(utente)
    caricato = _blocca(caricato)
    with caricato.file.open("rb") as file:
        voci = analizza(leggi(file))
    if any(v.anomalie for v in voci):
        raise RegolaViolata("Ci sono anomalie da correggere: nessun evento è stato importato.")
    if impronta(voci) != impronta_vista:
        raise RegolaViolata("Nel frattempo i dati sono cambiati: ricontrolla l'anteprima.")
    nuovi = 0
    for voce in voci:
        riga = voce.riga
        dati = {
            "titolo": riga.titolo,
            "scadenza_preventivo": riga.scadenza_preventivo,
            "scadenza_consuntivo": riga.scadenza_consuntivo,
        }
        if voce.evento:
            evento = Evento.objects.select_for_update().get(pk=voce.evento.pk)
            aggiorna_campi(evento, dati, utente=utente)
            if not evento.convalidato:
                evento.convalidato = True
                evento.save(update_fields=["convalidato"])
                registra("evento.convalidato", evento, utente=utente)
        else:
            evento = Evento.objects.create(
                **dati, codice_buonacaccia=riga.codice or None, creato_da=utente
            )
            registra("evento.creato", evento, utente=utente, import_=caricato.pk)
            nuovi += 1
        persone = [Persona(p.capo, p.email) for p in voce.persone if p.capo]
        attuali = evento.capicampo.attivi().count()  # type: ignore[attr-defined]
        imposta_capicampo(
            evento, persone, utente=utente, togli_altri=len(persone) == 2 or attuali == 1
        )
    caricato.stato = ImportEventi.Stato.CONFERMATO
    caricato.concluso_il = timezone.now()
    caricato.riepilogo = {"nuovi": nuovi, "aggiornati": len(voci) - nuovi}
    caricato.save()
    registra("eventi.import", caricato, utente=utente, **caricato.riepilogo)
    return caricato.riepilogo


@transaction.atomic
def annulla(caricato: ImportEventi, *, utente: Any) -> None:
    """L'import annullato non serve più: si toglie anche il file."""
    _solo_segreteria(utente)
    caricato = _blocca(caricato)
    elimina_file_dopo(caricato.file)
    caricato.stato, caricato.concluso_il = ImportEventi.Stato.ANNULLATO, timezone.now()
    caricato.file = ""
    caricato.save()


def modello() -> bytes:
    """Il file vuoto da compilare, con le istruzioni in un secondo foglio."""
    libro = Workbook()
    foglio = libro.worksheets[0]
    foglio.title = "Eventi"
    foglio.append(list(COLONNE.values()))
    foglio.freeze_panes = "A2"
    for n, campo in enumerate(COLONNE, start=1):
        foglio.cell(1, n).font = Font(bold=True)
        lettera = get_column_letter(n)
        foglio.column_dimensions[lettera].width = max(18, len(COLONNE[campo]) + 4)
        if campo.startswith("scadenza"):
            foglio.column_dimensions[lettera].number_format = "DD/MM/YYYY"
    istruzioni = libro.create_sheet("Istruzioni")
    for riga in (
        "Scrivi un evento per riga nel foglio «Eventi», senza cambiare le intestazioni.",
        "Sono facoltativi: codice e link di BuonaCaccia, codice socio ed email del capocampo 2.",
        "Se indichi il capocampo 2 servono sia il codice socio sia l'email.",
        "Basta uno tra codice e link di BuonaCaccia: l'altro si ricava da solo.",
        "Un codice BuonaCaccia già presente aggiorna quell'evento; senza codice ne nasce uno nuovo.",
        "Le scadenze sono date (31/12/2026); quella del consuntivo viene dopo quella del preventivo.",
    ):
        istruzioni.append([riga])
    istruzioni.column_dimensions["A"].width = 100
    uscita = io.BytesIO()
    libro.save(uscita)
    return uscita.getvalue()


GIORNI_FILE = 30


@transaction.atomic
def elimina_file_scaduti() -> int:
    """Il file contiene nomi ed email dei capicampo (A-08). Senza file l'anteprima si annulla."""
    limite = timezone.now() - datetime.timedelta(days=GIORNI_FILE)
    scaduti = ImportEventi.objects.select_for_update().filter(caricato_il__lt=limite)
    quanti = 0
    for caricato in scaduti.exclude(file=""):
        elimina_file_dopo(caricato.file)
        caricato.file = ""
        if caricato.stato == ImportEventi.Stato.ANTEPRIMA:
            caricato.stato, caricato.concluso_il = ImportEventi.Stato.ANNULLATO, timezone.now()
        caricato.save()
        quanti += 1
    return quanti
