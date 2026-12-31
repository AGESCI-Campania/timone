"""Quali azioni mostrare su una nota. I permessi veri li controlla ogni servizio."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from django import forms

from . import anticipi, inviti, link, passaggi, transizioni
from .compilazione import agisce_come_titolare, riprova_distanze
from .forms import (
    AnticipoImportoForm,
    CentroForm,
    IdentitaForm,
    LinkForm,
    MotivoForm,
    PagamentoForm,
    RestituzioneForm,
    RilievoForm,
)
from .interfacce import Persona, piattaforma
from .models import Anticipo, Impostazioni, NotaSpese, Stato, StatoAnticipo


@dataclass(frozen=True)
class Azione:
    etichetta: str
    spiegazione: str
    esegui: Callable[[Any, Any, dict[str, Any]], object]
    form: Callable[..., forms.Form] | None = None
    tema: str = "primary"
    fatto: str = "Fatto."


def _righe(nota: NotaSpese, **kwargs: Any) -> forms.Form:
    return RilievoForm(righe=nota.righe.select_related("categoria"), **kwargs)


def _centro(documento: NotaSpese | Anticipo, **kwargs: Any) -> forms.Form:
    return CentroForm(
        centri=piattaforma().centri(), initial={"centro": documento.centro_id}, **kwargs
    )


def _pagamento(nota: NotaSpese, **kwargs: Any) -> forms.Form:
    da_pagare = anticipi.conto(nota).da_pagare
    return PagamentoForm(
        senza_bonifico=da_pagare == 0, initial={"importo_visto": da_pagare}, **kwargs
    )


def _restituzione(anticipo: Anticipo, **kwargs: Any) -> forms.Form:
    return RestituzioneForm(initial={"importo_visto": anticipo.da_restituire}, **kwargs)


def _link(nota: NotaSpese, **kwargs: Any) -> forms.Form:
    p = piattaforma()
    attuale = link.di(nota)
    persona = p.persona(f"capo-{nota.capo_id}" if nota.capo_id else f"esterno-{nota.esterno_id}")
    email = attuale.email if attuale else (p.email_di(persona) if persona else "")
    return LinkForm(segreteria=p.email_segreteria(), initial={"email": email}, **kwargs)


AZIONI: dict[str, Azione] = {
    "manda-link": Azione(
        "Manda il link",
        "La persona riceve via email un link per seguire la nota e, se è in bozza, compilarla senza "
        "account. I link mandati prima smettono di funzionare.",
        lambda n, u, d: inviti.manda_link(n, u, **d),
        _link,
        "secondary",
        "Link mandato.",
    ),
    "annulla-link": Azione(
        "Annulla il link",
        "Il link smette subito di funzionare. La nota resta e la puoi completare tu.",
        lambda n, u, d: inviti.annulla_link(n, u),
        tema="secondary",
        fatto="Link annullato.",
    ),
    "manda-codice": Azione(
        "Rimanda il codice di conferma",
        "Il codice arriva solo alla persona, che lo scrive nella pagina della nota.",
        lambda n, u, d: inviti.manda_codice(n, u),
        fatto="Codice mandato.",
    ),
    "identita": Azione(
        "Registra la verifica dell'identità",
        "Usala se la persona non riceve il codice, dopo averla sentita per telefono o vista di persona. "
        "Non usare solo i recapiti scritti nella nota.",
        lambda n, u, d: inviti.verifica_identita(n, u, d["come"]),
        lambda nota, **k: IdentitaForm(**k),
        fatto="Verifica registrata.",
    ),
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
        "Fai prima il bonifico, poi registralo qui. Se l'anticipo copre tutte le spese il bonifico "
        "non serve: indica solo la data. Una nota pagata non si può più cambiare.",
        lambda n, u, d: transizioni.liquida(n, u, **d),
        _pagamento,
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


def _sul_link(nota: NotaSpese) -> list[str]:
    attuale = link.di(nota)
    if nota.stato in link.FINITE or not nota.per_conto:
        return []
    if nota.capo_id and inviti.ha_account(Persona(f"capo-{nota.capo_id}", "")):
        return []
    return ["manda-link", "annulla-link"] if attuale and attuale.valido else ["manda-link"]


def possibili(nota: NotaSpese, utente: Any) -> list[str]:
    titolare = agisce_come_titolare(utente, nota)
    segreteria = piattaforma().e_segreteria(utente)
    nomi: list[str] = []
    if segreteria:
        if nota.stato == Stato.INVIATA:
            nomi.append("prendi-in-carico")
        if nota.numero and inviti.da_verificare(nota) and nota.stato not in link.FINITE:
            nomi += ["manda-codice", "identita"]
        if nota.stato == Stato.IN_VERIFICA:
            nomi += ["approva", "centro", "integrazione", "richiesta-conferma", "respingi"]
        if nota.stato == Stato.AUTORIZZATA:
            nomi.append("pagamento")
        if nota.numero and Impostazioni.correnti().originali and nota.allegati.exists():
            nomi.append(
                "originali-mancanti" if nota.originali_ricevuti_il else "originali-ricevuti"
            )
        nomi += _sul_link(nota)
    if passaggi.puo_decidere(utente, nota):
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


AZIONI_ANTICIPO: dict[str, Azione] = {
    "prendi-in-carico": Azione(
        "Prendi in carico",
        "L'anticipo passa in verifica e il capo non può più annullarlo.",
        lambda a, u, d: anticipi.prendi_in_carico(a, u),
        fatto="Anticipo preso in carico.",
    ),
    "approva": Azione(
        "Approva",
        "L'anticipo passa a chi deve autorizzarlo. Il capo riceve un avviso.",
        lambda a, u, d: anticipi.approva(a, u),
        tema="success",
        fatto="Anticipo approvato.",
    ),
    "importo": Azione(
        "Correggi l'importo",
        "L'importo chiesto dal capo resta visibile.",
        lambda a, u, d: anticipi.correggi_importo(a, u, d["importo"], d["motivo"]),
        lambda anticipo, **k: AnticipoImportoForm(initial={"importo": anticipo.importo}, **k),
        "secondary",
        "Importo corretto.",
    ),
    "centro": Azione(
        "Cambia centro di costo",
        "Il cambio resta nello storico.",
        lambda a, u, d: anticipi.imposta_centro(a, u, d["centro"]),
        _centro,
        fatto="Centro di costo salvato.",
    ),
    "respingi": Azione(
        "Respingi",
        "La richiesta si chiude e non si può riaprire. Il capo riceve il motivo.",
        lambda a, u, d: anticipi.respingi(a, u, d["motivo"]),
        lambda anticipo, **k: MotivoForm(**k),
        "danger",
        "Anticipo respinto.",
    ),
    "autorizza": Azione(
        "Autorizza",
        "La tua autorizzazione resta registrata sull'anticipo e non si può ritirare.",
        lambda a, u, d: anticipi.autorizza(a, u),
        tema="success",
        fatto="Autorizzazione registrata.",
    ),
    "rimanda": Azione(
        "Rimanda alla segreteria",
        "L'anticipo torna in verifica. Le autorizzazioni già date andranno ripetute.",
        lambda a, u, d: anticipi.rimanda(a, u, d["motivo"]),
        lambda anticipo, **k: MotivoForm(**k),
        "secondary",
        "Anticipo rimandato alla segreteria.",
    ),
    "eroga": Azione(
        "Registra il versamento",
        "Fai prima il bonifico, poi registralo qui. Da questo momento l'importo è impegnato sul "
        "budget, finché l'anticipo non si chiude.",
        lambda a, u, d: anticipi.eroga(a, u, data=d["data"], riferimento=d["riferimento"]),
        lambda anticipo, **k: PagamentoForm(**k),
        fatto="Versamento registrato.",
    ),
    "restituzione": Azione(
        "Registra la restituzione",
        "Registrala solo quando il denaro è arrivato: l'anticipo si chiude.",
        lambda a, u, d: anticipi.registra_restituzione(a, u, **d),
        _restituzione,
        fatto="Restituzione registrata: l'anticipo è chiuso.",
    ),
    "annulla-autorizzato": Azione(
        "Annulla, non serve più",
        "Per esempio perché l'evento non si fa. Il denaro non è ancora stato versato. Il capo riceve "
        "il motivo.",
        lambda a, u, d: anticipi.annulla(a, u, d["motivo"]),
        lambda anticipo, **k: MotivoForm(**k),
        "danger",
        "Anticipo annullato.",
    ),
    "annulla": Azione(
        "Annulla la richiesta",
        "La richiesta resta nell'elenco come annullata.",
        lambda a, u, d: anticipi.annulla(a, u),
        tema="danger",
        fatto="Richiesta annullata.",
    ),
}


def possibili_anticipo(anticipo: Anticipo, utente: Any) -> list[str]:
    nomi: list[str] = []
    if piattaforma().e_segreteria(utente):
        if anticipo.stato == StatoAnticipo.RICHIESTO:
            nomi.append("prendi-in-carico")
        if anticipo.stato == StatoAnticipo.IN_VERIFICA:
            nomi += ["approva", "importo", "centro", "respingi"]
        if anticipo.stato == StatoAnticipo.AUTORIZZATO:
            nomi += ["eroga", "annulla-autorizzato"]
        if anticipi.si_puo_restituire(anticipo):
            nomi.append("restituzione")
    if passaggi.puo_decidere(utente, anticipo):
        nomi += ["autorizza", "rimanda"]
    if anticipo.stato == StatoAnticipo.RICHIESTO and agisce_come_titolare(utente, anticipo):
        nomi.append("annulla")
    return nomi
