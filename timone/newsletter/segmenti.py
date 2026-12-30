"""Pubblici pubblicati come segmenti di OneSignal (D-51)."""

import datetime
from typing import Any

from django.core.exceptions import ValidationError
from django.utils import timezone

from .client import ClientOneSignal, EsitoIncerto, NonTrovato, Rifiutato, SegmentoRemoto
from .etichette import filtri_di
from .models import AppOneSignal, Segmento

POSTI = 10  # piano Growth (D-51)
RIPROVA_DOPO = datetime.timedelta(minutes=30)
S = Segmento.Stato


def posti_occupati(app: AppOneSignal) -> int:
    """Quelli di Timone, anche in arrivo o in ritiro, più quelli creati a mano su OneSignal."""
    return app.segmenti.count() + app.altri_segmenti


def _problema(segmento: Segmento, testo: str) -> None:
    segmento.problema, segmento.tentato_il = testo[:300], timezone.now()
    segmento.save(update_fields=["problema", "tentato_il"])


def _in_sospeso(segmento: Segmento) -> bool:
    try:
        diverso = filtri_di(segmento.pubblico) != segmento.filtri_inviati
    except ValidationError:
        diverso = True
    diverso = diverso or segmento.pubblico.nome != segmento.nome_inviato
    if segmento.stato == S.PUBBLICATO and not diverso and not segmento.problema:
        return False
    # Dopo un problema si riprova più tardi, o appena il pubblico viene corretto
    return (
        not segmento.problema
        or segmento.tentato_il is None
        or segmento.tentato_il < timezone.now() - RIPROVA_DOPO
        or segmento.pubblico.aggiornato_il > segmento.tentato_il
    )


def da_aggiornare(app: AppOneSignal) -> bool:
    """Da pubblicare, da ritirare, o con il pubblico cambiato: anche solo l'anno in corso."""
    return any(_in_sospeso(s) for s in app.segmenti.select_related("pubblico"))


def descrizione(segmento: Segmento) -> str:
    return f"Gestito da Timone: non modificarlo a mano. ({segmento.segno})"


def aggiorna(app: AppOneSignal, onesignal: ClientOneSignal, *, completo: bool) -> None:
    segmenti = list(app.segmenti.select_related("pubblico"))
    if not completo and not da_aggiornare(app):
        return
    remoti = onesignal.segmenti()
    nostri = {str(s.segno) for s in segmenti}
    noti = {s.onesignal_id for s in segmenti}
    altri = [
        r
        for r in remoti
        if r.attivo and r.id not in noti and not any(n in r.descrizione for n in nostri)
    ]
    AppOneSignal.objects.filter(pk=app.pk).update(altri_segmenti=len(altri))
    # Prima i ritiri: liberano posti
    for segmento in sorted(segmenti, key=lambda s: s.stato != S.DA_RITIRARE):
        remoto = next(
            (
                r
                for r in remoti
                if r.id == segmento.onesignal_id or str(segmento.segno) in r.descrizione
            ),
            None,
        )
        try:
            if segmento.stato == S.DA_RITIRARE:
                if remoto is not None:
                    onesignal.elimina_segmento(remoto.id)
                Segmento.objects.filter(pk=segmento.pk, stato=S.DA_RITIRARE).delete()
            else:
                _pubblica(segmento, remoto, onesignal)
        except EsitoIncerto:
            _problema(segmento, "OneSignal non ha risposto: Timone riproverà da solo.")
        except Rifiutato, NonTrovato:
            _problema(
                segmento,
                "OneSignal ha rifiutato il segmento: controlla che ci siano posti liberi, che non "
                "ce ne sia un altro con lo stesso nome e che non sia usato in un percorso automatico.",
            )


def _pubblica(
    segmento: Segmento, remoto: SegmentoRemoto | None, onesignal: ClientOneSignal
) -> None:
    nome = segmento.pubblico.nome
    try:
        filtri = filtri_di(segmento.pubblico)
    except ValidationError as errore:
        _problema(segmento, " ".join(errore.messages))  # su OneSignal resta quello di prima
        return
    campi: dict[str, Any] = {"filtri_inviati": filtri, "nome_inviato": nome, "problema": ""}
    if remoto is None:
        # Mai pubblicato, o cancellato a mano da OneSignal
        campi["onesignal_id"] = onesignal.crea_segmento(nome, descrizione(segmento), filtri)
        campi["pubblicato_il"] = timezone.now()
    else:
        campi["onesignal_id"] = remoto.id
        if filtri != segmento.filtri_inviati or nome != remoto.nome:
            onesignal.modifica_segmento(remoto.id, nome, filtri)
    Segmento.objects.filter(pk=segmento.pk).update(**campi)
    # Un ritiro chiesto nel frattempo resta
    Segmento.objects.filter(pk=segmento.pk, stato=S.DA_PUBBLICARE).update(stato=S.PUBBLICATO)
