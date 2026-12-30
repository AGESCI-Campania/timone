"""PDF del bilancio, fedeli al modello nazionale 3.03 e sempre sotto 1 MB (D-44)."""

import logging
import re
from typing import Any
from uuid import uuid4

from django.core.files.base import ContentFile
from django.db import transaction
from django.template.loader import render_to_string
from django.utils.text import slugify

from timone.accounts import permessi
from timone.core.cifratura import cifra, decifra
from timone.core.storico import registra
from timone.eventi.impostazioni import iban_regione
from timone.eventi.models import Evento, ImpostazioniEventi
from timone.eventi.services import RegolaViolata
from timone.eventi.visibilita import capocampo_di, e_soggetto

from .calcolo import Quadro, quadro
from .iban import a_gruppi, normalizza
from .models import Bilancio, DatiSegreteria, DocumentoGenerato
from .voci import A_QUOTA, ALTRE, PERIODI, VOCI_STAFF, Fase, Voce, causali_del

# Ogni PDF scriverebbe nel log una decina di righe di avanzamento
for _nome in ("weasyprint.progress", "fontTools"):
    logging.getLogger(_nome).setLevel(logging.WARNING)

BYTE_MASSIMI = 1_000_000  # limite di BuonaCaccia
REGIONE = "Campania"
Tipo = DocumentoGenerato.Tipo


class DocumentoTroppoGrande(RegolaViolata):
    pass


def crea_pdf(modello: str, contesto: dict[str, Any], *, bozza: bool = False) -> bytes:
    # Import qui: WeasyPrint carica Pango, che non serve al resto del sito
    from weasyprint import HTML
    from weasyprint.urls import URLFetcher

    testo = render_to_string(
        f"bilanci/pdf/{modello}.html", {**contesto, "regione": REGIONE, "bozza": bozza}
    )
    # Nessuna risorsa esterna: il documento è tutto nel template
    pdf = HTML(string=testo, url_fetcher=URLFetcher(allowed_protocols=())).write_pdf()
    if len(pdf) >= BYTE_MASSIMI:
        raise DocumentoTroppoGrande(
            "Il PDF supera 1 MB, il limite di BuonaCaccia: riduci le righe."
        )
    return pdf


def capi_evento(evento: Evento) -> str:
    attivi = evento.capicampo.attivi().select_related("capo")  # type: ignore[attr-defined]
    return ", ".join(c.capo.nome_completo for c in attivi)


def _uscite(attuale: Quadro, preventivo: Quadro | None) -> list[dict[str, Any]]:
    """Gruppi di uscite per periodo, con accanto l'importo a preventivo."""
    return [
        {
            "classe": f"periodo-{periodo}",
            "titolo": titolo,
            "righe": [
                {
                    "etichetta": causale.label,
                    "uscita": attuale.uscita(causale),
                    "preventivo": preventivo.uscita(causale).totale if preventivo else None,
                }
                for causale in causali_del(periodo)
            ],
        }
        for periodo, _, titolo in PERIODI
    ]


def _riga_entrata(
    etichetta: str, voce: Voce, attuale: Quadro, prima: Quadro | None, gruppo: str = ""
) -> dict[str, Any]:
    """Una riga delle entrate com'è nel modello; `assente` sono le caselle annerite."""
    riga, vecchia = attuale.entrata(voce), prima.entrata(voce) if prima else None
    # Nel modello queste voci hanno la sola colonna della cassa: la banca si annerisce se è vuota
    solo_cassa = voce in (Voce.FONDO, Voce.BUONACACCIA, *VOCI_STAFF)
    return {
        "etichetta": etichetta,
        "gruppo": gruppo,
        "riga": riga,
        "a_quota": voce in A_QUOTA,
        "altra": voce in ALTRE,
        "assente": riga is None,
        "prima": vecchia.totale if vecchia else None,
        "banca_assente": riga is None or (solo_cassa and not riga.banca),
    }


def _entrate(attuale: Quadro, prima: Quadro | None) -> list[dict[str, Any]]:
    metodo = attuale.variante == "METODO"
    comitato = "Comitato Regionale" if metodo else "Regionale"
    staff = "Quote iscrizioni al campo" if metodo else "CAMPO FISSO e MOBILE"
    voci = [
        (f'"Fondo Gestione" dal {comitato} e/o Nazionale', Voce.FONDO, ""),
        ("Quote iscrizioni su BuonaCaccia", Voce.BUONACACCIA, ""),
        ("Altre quote iscrizioni su BuonaCaccia", Voce.BUONACACCIA_2, ""),
        ("Quote partecipazione al campo", Voce.CAMPO, ""),
        ("Staff educativo" if metodo else "Staff Formativo", Voce.STAFF, staff),
        ("Staff logistico" if metodo else "Staff Logistico", Voce.STAFF_LOGISTICO, staff),
        ("Altre entrate (specificare)", Voce.ALTRE_1, ""),
        ("Altre entrate (specificare)", Voce.ALTRE_2, ""),
    ]
    if not metodo and attuale.fase == Fase.PREVENTIVO:  # il foglio 6 non ha questa riga
        voci = [v for v in voci if v[1] != Voce.BUONACACCIA_2]
    return [_riga_entrata(e, v, attuale, prima, g) for e, v, g in voci]


def contesto_bilancio(bilancio: Bilancio) -> dict[str, Any]:
    evento, attuale = bilancio.evento, quadro(bilancio)
    prima = None
    if bilancio.fase == Fase.CONSUNTIVO:
        prima = quadro(Bilancio.objects.get(evento=evento, fase=Fase.PREVENTIVO))
    metodo = attuale.variante == "METODO"
    preventivo = bilancio.fase == Fase.PREVENTIVO
    numeri = {
        (True, True): (1, 2),
        (True, False): (3, 4),
        (False, True): (5, 6),
        (False, False): (7, 8),
    }
    foglio_nota, foglio_bilancio = numeri[metodo, preventivo]
    return {
        "evento": evento,
        "capi_evento": capi_evento(evento),
        "bilancio": bilancio,
        "quadro": attuale,
        "prima": prima,
        "metodo": metodo,
        "preventivo": preventivo,
        "foglio_nota": foglio_nota,
        "foglio_bilancio": foglio_bilancio,
        "area": "Area Metodo" if metodo else "Fo.Ca.",
        "entrate": _entrate(attuale, prima),
        "uscite": _uscite(attuale, prima),
        "righe": bilancio.righe.all(),  # type: ignore[attr-defined]
    }


def anteprima(bilancio: Bilancio) -> bytes:
    """Con la filigrana BOZZA; non si salva."""
    return crea_pdf("bilancio", contesto_bilancio(bilancio), bozza=True)


def _salva(
    evento: Evento, tipo: str, pdf: bytes, *, utente: Any, riservato: bool = False
) -> DocumentoGenerato:
    documento = DocumentoGenerato(evento=evento, tipo=tipo, creato_da=utente, riservato=riservato)
    # Nome senza dati leggibili: il file non ha mai un indirizzo pubblico
    nome = f"{evento.pk}/{uuid4().hex}.pdf"
    documento.file.save(nome, ContentFile(pdf), save=True)
    registra("bilancio.documento", documento, utente=utente, tipo=tipo, evento=evento.pk)
    return documento


def genera_definitivo(bilancio: Bilancio, *, utente: Any) -> DocumentoGenerato:
    pdf = crea_pdf("bilancio", contesto_bilancio(bilancio))
    return _salva(bilancio.evento, bilancio.fase, pdf, utente=utente)


# --- Dichiarazione sul saldo -----------------------------------------------------------------


def imposta_iban(bilancio: Bilancio, iban: str, intestatario: str) -> None:
    """IBAN per l'integrazione: sempre scritto a mano, cifrato, mai nello storico."""
    intestatario = intestatario.strip()
    if not iban.strip() or not intestatario:
        raise RegolaViolata("L'evento è in perdita: indica IBAN e intestatario per l'integrazione.")
    if len(intestatario) > 150:
        raise RegolaViolata("Il nome dell'intestatario è troppo lungo.")
    try:
        bilancio.iban_cifrato = cifra(normalizza(iban))
    except ValueError as errore:
        raise RegolaViolata(str(errore)) from None
    bilancio.intestatario = intestatario


def causale_avanzo(evento: Evento) -> str:
    """«Avanzo [evento] – data – luogo – capi evento»."""
    periodo = f"{evento.dal:%d/%m/%Y}" if evento.dal else ""
    if evento.al and evento.al != evento.dal:
        periodo += f"-{evento.al:%d/%m/%Y}"
    return f"Avanzo {evento.titolo} – {periodo} – {evento.localita} – {capi_evento(evento)}"


def genera_dichiarazione(bilancio: Bilancio, *, utente: Any) -> DocumentoGenerato | None:
    """None se c'è un avanzo e manca l'IBAN della Regione."""
    saldo, evento = quadro(bilancio).saldo, bilancio.evento
    contesto = {
        "evento": evento,
        "capi_evento": capi_evento(evento),
        "saldo": saldo,
        "importo": abs(saldo),
        "data": bilancio.inviato_il,
    }
    if saldo > 0:
        iban = iban_regione()
        if not iban:
            return None
        contesto |= {
            "iban": a_gruppi(iban),
            "intestatario": ImpostazioniEventi.correnti().intestatario_regione,
            "causale": causale_avanzo(evento),
        }
    elif saldo < 0:
        contesto |= {
            "iban": a_gruppi(decifra(bilancio.iban_cifrato)),
            "intestatario": bilancio.intestatario,
        }
    pdf = crea_pdf("dichiarazione", contesto)
    return _salva(evento, Tipo.DICHIARAZIONE, pdf, utente=utente, riservato=saldo < 0)


def manca_dichiarazione(evento: Evento, consuntivo: Bilancio) -> bool:
    return bool(
        consuntivo.inviato_il
        and not DocumentoGenerato.objects.filter(
            evento=evento, tipo=Tipo.DICHIARAZIONE, superato_il__isnull=True
        ).exists()
    )


@transaction.atomic
def completa_dichiarazione(evento: Evento, *, utente: Any) -> DocumentoGenerato:
    """Dopo l'inserimento dell'IBAN della Regione, per un consuntivo già inviato."""
    from .transizioni import blocca

    if not (permessi.e_segreteria(utente) or e_soggetto(utente, evento)):
        raise RegolaViolata("Non puoi generare la dichiarazione di questo evento.")
    _, consuntivo = blocca(evento)
    if not manca_dichiarazione(evento, consuntivo):
        raise RegolaViolata("La dichiarazione c'è già, o il consuntivo non è ancora inviato.")
    documento = genera_dichiarazione(consuntivo, utente=utente)
    if documento is None:
        raise RegolaViolata("Manca l'IBAN della Regione: deve inserirlo la segreteria.")
    return documento


# --- Accesso ai documenti --------------------------------------------------------------------


def puo_scaricare(utente: Any, documento: DocumentoGenerato) -> bool:
    """Per chi vede già l'evento. Con l'IBAN dei capicampo: solo loro, i delegati e la segreteria."""
    if not documento.riservato or permessi.e_segreteria(utente):
        return True
    evento = documento.evento
    return capocampo_di(utente, evento) is not None or e_soggetto(utente, evento)


def nome_file(evento: Evento, tipo: str) -> str:
    titolo = re.sub("-+", "-", slugify(evento.titolo))[:60].strip("-") or f"evento-{evento.pk}"
    return f"{tipo.lower()}-{titolo}.pdf"


# --- Statistiche -----------------------------------------------------------------------------


def contesto_statistiche(evento: Evento, consuntivo: Bilancio) -> dict[str, Any]:
    q = quadro(consuntivo)
    metodo = q.variante == "METODO"
    dati = DatiSegreteria.objects.filter(pk=evento.pk).first() or DatiSegreteria(evento=evento)
    prima, durante, dopo = (gruppo for _, gruppo in q.uscite_per_periodo())
    etichette = (
        "Costo accantonamento evento",
        "Costo spostamenti e trasporti",
        "Costo vitto evento",
        "Costo cancelleria e stampati",
        "Costo viaggi staff",
        "Costo materiale vario",
        "Costo relatori",
        "Costo varie",
    )
    campi = [
        (campo.verbose_name, campo.name, getattr(dati, campo.name))
        for campo in DatiSegreteria._meta.fields
        if campo.name.endswith("_cent")
    ]
    return {
        "evento": evento,
        "capi_evento": capi_evento(evento),
        "quadro": q,
        "metodo": metodo,
        "area": "Area Metodo" if metodo else "Fo.Ca.",
        "foglio": 10 if metodo else 11,
        "entrate": [(r.definizione.etichetta, r.totale) for r in q.entrate],
        "costo_prima": sum(r.totale for r in prima),
        "costi_campo": [(e, r.totale) for e, r in zip(etichette, durante, strict=True)],
        "costo_dopo": sum(r.totale for r in dopo),
        "dati_segreteria": campi,
        "avanzo": max(q.saldo, 0),
        "disavanzo": max(-q.saldo, 0),
    }


def pdf_statistiche(evento: Evento, consuntivo: Bilancio) -> bytes:
    return crea_pdf("statistiche", contesto_statistiche(evento, consuntivo))
