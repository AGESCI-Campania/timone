"""Segnalazioni non bloccanti per chi verifica e autorizza (D-20, D-21, D-22, D-24)."""

import datetime

from . import anticipi, inviti
from .interfacce import piattaforma
from .models import Anticipo, CategoriaSpesa, Impostazioni, NotaSpese, RigaSpesa, Stato

# Una nota chiusa senza rimborso non può essere un doppio rimborso
_SENZA_RIMBORSO = (Stato.BOZZA, Stato.RESPINTA, Stato.ANNULLATA, Stato.DECADUTA)


def _periodo(riga: RigaSpesa) -> tuple[datetime.date, datetime.date]:
    """Andata e ritorno con la stessa targa: l'auto è occupata per tutto il viaggio."""
    if riga.categoria.calcolo != CategoriaSpesa.Calcolo.ANDATA_RITORNO:
        return riga.data, riga.data
    date = [
        r.data
        for r in riga.nota.righe.all()
        if r.targa == riga.targa and r.categoria.calcolo == CategoriaSpesa.Calcolo.ANDATA_RITORNO
    ]
    return min(date), max(date)


def _doppi_passeggeri(riga: RigaSpesa) -> list[str]:
    capi = [p.capo_id for p in riga.passeggeri.all() if p.capo_id]
    if not capi:
        return []
    altre = (
        RigaSpesa.objects.filter(
            nota__evento=riga.nota.evento_id,
            nota__capo__in=capi,
            partenza=riga.partenza_id,
            arrivo=riga.arrivo_id,
        )
        .exclude(nota=riga.nota_id)
        .exclude(nota__stato__in=_SENZA_RIMBORSO)
        .select_related("nota__capo")
    )
    return [
        f"{a.nota.beneficiario}, passeggero da {riga.partenza} a {riga.arrivo}, ha chiesto il "
        f"rimborso della stessa tratta ({a.nota})."
        for a in altre
    ]


def _targhe_sovrapposte(riga: RigaSpesa) -> list[str]:
    if not riga.targa:
        return []
    inizio, fine = _periodo(riga)
    altre = (
        RigaSpesa.objects.filter(targa=riga.targa)
        .exclude(nota=riga.nota_id)
        .exclude(nota__stato__in=_SENZA_RIMBORSO)
        .select_related("nota", "categoria")
        .prefetch_related("nota__righe__categoria")
    )
    trovate = []
    for altra in altre:
        altro_inizio, altra_fine = _periodo(altra)
        if inizio <= altra_fine and altro_inizio <= fine:
            trovate.append(f"La targa {riga.targa} compare negli stessi giorni in {altra.nota}.")
    return trovate


def _non_ancora_impegnato(nota: NotaSpese) -> int:
    """Quanto la nota aggiungerebbe all'impegnato: ciò che copre l'anticipo c'è già."""
    gia = sum(
        a.importo
        for a in anticipi.conto(nota).anticipi
        if (a.centro_id, a.anno_erogazione) == (nota.centro_id, nota.anno_spesa)
    )
    return max(0, nota.totale - gia)


def segnalazioni(nota: NotaSpese) -> list[str]:
    testi: list[str] = []
    if inviti.da_verificare(nota):
        testi.append(
            "Identità da confermare: chi ha compilato la nota con il link non ha ancora scritto il "
            "codice ricevuto via email. Prima di approvarla rimanda il codice, o verifica in un altro "
            "modo e registralo."
        )
    if inviti.manca_codice_fiscale(nota):
        testi.append("Manca il codice fiscale del beneficiario.")
    for riga in nota.righe.select_related("categoria", "partenza", "arrivo", "nota"):
        if riga.importo is None:
            motivo = (
                "la distanza" if riga.km is None else f"una tariffa per il {riga.data:%d/%m/%Y}"
            )
            testi.append(f"{riga}: manca {motivo}, l'importo non è calcolato.")
        if riga.categoria.in_auto:
            testi += _doppi_passeggeri(riga) + _targhe_sovrapposte(riga)
    if nota.intestatario_diverso:
        testi.append(
            f"Il conto è intestato a {nota.intestatario}, il beneficiario è {nota.beneficiario}."
        )
    if (
        Impostazioni.correnti().originali
        and nota.originali_ricevuti_il is None
        and nota.stato not in _SENZA_RIMBORSO
        and nota.allegati.exists()
    ):
        testi.append("Gli originali di carta non sono ancora arrivati.")
    if not nota.evento.convalidato:
        testi.append(f"L'evento «{nota.evento}» è da convalidare.")
    if nota.numero and nota.stato not in (*_SENZA_RIMBORSO, Stato.LIQUIDATA):
        in_corso = Anticipo.objects.filter(
            stato__in=anticipi.NON_EROGATI, **anticipi.stessa_occasione(nota)
        )
        testi += [
            f"Per lo stesso evento c'è l'{str(a).lower()}, non ancora versato: se paghi la nota "
            "non serve più."
            for a in in_corso
        ]
    if nota.centro_id and nota.anno_spesa and nota.stato != Stato.LIQUIDATA:
        conto = piattaforma().conto_centro(nota.centro_id, nota.anno_spesa)
        in_piu = 0 if nota.stato in anticipi.IN_ATTESA_DI_PAGAMENTO else _non_ancora_impegnato(nota)
        if conto.budget is not None and conto.residuo_indicativo - in_piu < 0:
            testi.append(f"Con questa nota il centro «{nota.centro}» supera il budget.")
    return list(dict.fromkeys(testi))
