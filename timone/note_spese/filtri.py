"""Filtri degli elenchi di note e anticipi: gli stessi per le pagine e per i file esportati."""

from dataclasses import dataclass
from typing import Any

from django.db.models import Q, QuerySet

from .models import NotaSpese, Stato, StatoAnticipo


@dataclass(frozen=True)
class Filtri:
    cerca: str = ""
    stato: str = ""
    anno: str = ""
    centro: str = ""

    @classmethod
    def da(cls, dati: Any) -> Filtri:
        """Dai parametri dell'indirizzo; ciò che non è valido vale come non indicato."""
        cerca, stato, anno, centro = (
            dati.get(c, "").strip()[:100] for c in ("cerca", "stato", "anno", "centro")
        )
        return cls(
            cerca,
            stato if stato in (*Stato.values, *StatoAnticipo.values) else "",
            anno if anno.isdecimal() and len(anno) == 4 else "",
            centro if centro.isdecimal() and len(centro) < 10 else "",
        )

    @property
    def senza_testo(self) -> dict[str, str]:
        """Per lo storico: il testo cercato può essere il nome di una persona."""
        return {c: v for c in ("stato", "anno", "centro") if (v := getattr(self, c))}

    def _comuni(self, documenti: QuerySet) -> QuerySet:
        for parola in self.cerca.split():
            condizione = (
                Q(evento__titolo__icontains=parola)
                | Q(capo__cognome__icontains=parola)
                | Q(capo__nome__icontains=parola)
                | Q(esterno__cognome__icontains=parola)
                | Q(esterno__nome__icontains=parola)
            )
            if documenti.model is NotaSpese:
                condizione |= Q(numero__icontains=parola)
            elif parola.isdecimal() and len(parola) < 10:
                condizione |= Q(pk=int(parola))
            documenti = documenti.filter(condizione)
        if self.stato:
            documenti = documenti.filter(stato=self.stato)
        if self.centro:
            documenti = documenti.filter(centro=int(self.centro))
        return documenti

    def note(self, note: QuerySet) -> QuerySet:
        note = self._comuni(note)
        return note.filter(anno_spesa=int(self.anno)) if self.anno else note

    def anticipi(self, anticipi: QuerySet) -> QuerySet:
        """L'anno di un anticipo è quello del versamento, o della richiesta se non c'è ancora."""
        anticipi = self._comuni(anticipi)
        if self.anno:
            anno = int(self.anno)
            anticipi = anticipi.filter(
                Q(anno_erogazione=anno) | Q(anno_erogazione=None, ultimo_anno=anno)
            )
        return anticipi
