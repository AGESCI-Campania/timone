"""Quali azioni mostrare su una nota. I permessi veri li controlla ogni servizio."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from django import forms

from . import transizioni
from .compilazione import agisce_come_titolare, riprova_distanze
from .forms import CentroForm, MotivoForm, PagamentoForm, RilievoForm
from .interfacce import piattaforma
from .models import Impostazioni, NotaSpese, Stato


@dataclass(frozen=True)
class Azione:
    etichetta: str
    spiegazione: str
    esegui: Callable[[NotaSpese, Any, dict[str, Any]], object]
    form: Callable[..., forms.Form] | None = None
    tema: str = "primary"
    fatto: str = "Fatto."


def _righe(nota: NotaSpese, **kwargs: Any) -> forms.Form:
    return RilievoForm(righe=nota.righe.select_related("categoria"), **kwargs)


def _centro(nota: NotaSpese, **kwargs: Any) -> forms.Form:
    return CentroForm(centri=piattaforma().centri(), initial={"centro": nota.centro_id}, **kwargs)


AZIONI: dict[str, Azione] = {
    "prendi-in-carico": Azione(
        "Prendi in carico",
        "La nota passa in verifica e il capo non può più annullarla.",
        lambda n, u, d: transizioni.prendi_in_carico(n, u),
        fatto="Nota presa in carico.",
    ),
    "approva": Azione(
        "Approva",
        "La nota passa a chi deve autorizzarla. Il capo riceve un avviso.",
        lambda n, u, d: transizioni.approva(n, u),
        tema="success",
        fatto="Nota approvata.",
    ),
    "centro": Azione(
        "Cambia centro di costo",
        "Il cambio resta nello storico.",
        lambda n, u, d: transizioni.imposta_centro(n, u, d["centro"]),
        _centro,
        fatto="Centro di costo salvato.",
    ),
    "integrazione": Azione(
        "Chiedi un nuovo giustificativo",
        "Il capo può rimandare la nota solo dopo aver caricato un nuovo file sulla spesa indicata.",
        lambda n, u, d: transizioni.chiedi_integrazione(n, u, d["riga"], d["motivo"]),
        _righe,
        "secondary",
        "Richiesta inviata al capo.",
    ),
    "richiesta-conferma": Azione(
        "Chiedi conferma di una correzione",
        "Prima correggi la spesa, poi spiega qui che cosa è cambiato: al capo basta confermare.",
        lambda n, u, d: transizioni.chiedi_conferma(n, u, d["riga"], d["motivo"]),
        _righe,
        "secondary",
        "Richiesta inviata al capo.",
    ),
    "respingi": Azione(
        "Respingi",
        "La nota si chiude senza rimborso e non si può riaprire. Il capo riceve il motivo.",
        lambda n, u, d: transizioni.respingi(n, u, d["motivo"]),
        lambda nota, **k: MotivoForm(**k),
        "danger",
        "Nota respinta.",
    ),
    "integra": Azione(
        "Rimanda in verifica",
        "Il nuovo giustificativo è stato caricato: la segreteria riprende la verifica.",
        lambda n, u, d: transizioni.integra(n, u),
        fatto="Nota rimandata in verifica.",
    ),
    "conferma": Azione(
        "Confermo la correzione",
        "Accetti la correzione della segreteria e la verifica prosegue.",
        lambda n, u, d: transizioni.conferma(n, u),
        fatto="Correzione confermata.",
    ),
    "autorizza": Azione(
        "Autorizza",
        "La tua autorizzazione resta registrata sulla nota e non si può ritirare.",
        lambda n, u, d: transizioni.autorizza(n, u),
        tema="success",
        fatto="Autorizzazione registrata.",
    ),
    "rimanda": Azione(
        "Rimanda alla segreteria",
        "La nota torna in verifica. Le autorizzazioni già date andranno ripetute.",
        lambda n, u, d: transizioni.rimanda(n, u, d["motivo"]),
        lambda nota, **k: MotivoForm(**k),
        "secondary",
        "Nota rimandata alla segreteria.",
    ),
    "pagamento": Azione(
        "Registra il pagamento",
        "Fai prima il bonifico, poi registralo qui. Una nota pagata non si può più cambiare.",
        lambda n, u, d: transizioni.liquida(n, u, data=d["data"], riferimento=d["riferimento"]),
        lambda nota, **k: PagamentoForm(**k),
        fatto="Pagamento registrato.",
    ),
    "originali-ricevuti": Azione(
        "Originali di carta ricevuti",
        "Segna che gli originali degli scontrini sono arrivati in segreteria.",
        lambda n, u, d: transizioni.segna_originali(n, u, True),
        tema="secondary",
    ),
    "originali-mancanti": Azione(
        "Originali non arrivati",
        "Toglie la conferma di aver ricevuto gli originali.",
        lambda n, u, d: transizioni.segna_originali(n, u, False),
        tema="secondary",
    ),
    "ricalcola": Azione(
        "Riprova a calcolare",
        "Richiede le distanze che mancano e ricalcola gli importi dell'auto.",
        lambda n, u, d: riprova_distanze(n, u),
        tema="secondary",
        fatto="Calcolo ripetuto.",
    ),
    "annulla": Azione(
        "Annulla la nota",
        "La nota resta nell'elenco come annullata. Per chiedere il rimborso ne servirà una nuova.",
        lambda n, u, d: transizioni.annulla(n, u),
        tema="danger",
        fatto="Nota annullata.",
    ),
}


def possibili(nota: NotaSpese, utente: Any) -> list[str]:
    titolare = agisce_come_titolare(utente, nota)
    segreteria = piattaforma().e_segreteria(utente)
    nomi: list[str] = []
    if segreteria:
        if nota.stato == Stato.INVIATA:
            nomi.append("prendi-in-carico")
        if nota.stato == Stato.IN_VERIFICA:
            nomi += ["approva", "centro", "integrazione", "richiesta-conferma", "respingi"]
        if nota.stato == Stato.AUTORIZZATA:
            nomi.append("pagamento")
        if nota.numero and Impostazioni.correnti().originali and nota.allegati.exists():
            nomi.append(
                "originali-mancanti" if nota.originali_ricevuti_il else "originali-ricevuti"
            )
    if transizioni.puo_decidere(utente, nota):
        nomi += ["autorizza", "rimanda"]
    if titolare:
        if nota.stato == Stato.DA_INTEGRARE and transizioni.integrazione_pronta(nota):
            nomi.append("integra")
        if nota.stato == Stato.DA_CONFERMARE:
            nomi.append("conferma")
    da_calcolare = (nota.stato == Stato.BOZZA and titolare) or (
        nota.stato == Stato.IN_VERIFICA and segreteria
    )
    if da_calcolare and nota.righe_da_calcolare:
        nomi.append("ricalcola")
    if titolare and nota.stato in (Stato.BOZZA, Stato.INVIATA):
        nomi.append("annulla")
    return nomi
