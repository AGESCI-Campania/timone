"""Collega il modulo a Timone: l'unico file che importa le altre app (D-03)."""

from collections.abc import Iterable
from typing import Any

from django.core.exceptions import ValidationError
from django.http import HttpResponseBase
from django.utils import timezone

from timone.accounts import permessi
from timone.accounts.models import Ruolo, User
from timone.anagrafica.anonimizzazione import scaduti
from timone.anagrafica.models import BeneficiarioEsterno, Capo, Incarico, TipoIncarico
from timone.centri.budget import situazione
from timone.centri.models import CentroDiCosto
from timone.core.file_privati import rispondi
from timone.core.models import Impostazioni
from timone.core.notifiche import Avviso, avvisa
from timone.core.storico import registra
from timone.eventi import services as eventi
from timone.eventi.models import Evento

from .interfacce import Collegio, Ente, Persona, Titolare

LIMITE = 15


def _gruppo(capo: Capo) -> str:
    censimento = capo.censimento
    return censimento.gruppo.nome if censimento else ""


def _persona(capo: Capo) -> Persona:
    return Persona(f"capo-{capo.pk}", str(capo), _gruppo(capo))


class PiattaformaTimone:
    ente = Ente(
        nome="AGESCI Regione Campania",
        codice_fiscale="80094100635",
        indirizzo="Via Strettola S. Anna alle Paludi 140, 80142 Napoli",
        dichiarazione="Le spese sostenute sono nell'esclusivo interesse dell'AGESCI",
    )

    # --- Permessi -----------------------------------------------------------------------

    def e_segreteria(self, utente: Any) -> bool:
        return permessi.e_segreteria(utente)

    def e_amministratore(self, utente: Any) -> bool:
        return permessi.e_amministratore(utente)

    def e_organizzazione(self, utente: Any) -> bool:
        return permessi.e_iro(utente)

    def capo_id(self, utente: Any) -> int | None:
        return utente.capo_id if permessi.e_capo(utente) else None

    def centri_incaricato(self, utente: Any) -> frozenset[int]:
        return permessi.centri_incaricato(utente)

    # --- Autorizzazione (D-19) ----------------------------------------------------------

    def _titolari(self, codice: str) -> tuple[Titolare, ...]:
        incarichi = (
            Incarico.objects.attivi(timezone.localdate())
            .filter(tipo__codice=codice)
            .select_related("capo")
            .order_by("capo__sesso", "pk")
        )
        return tuple({i.capo_id: Titolare(i.capo_id, str(i.capo)) for i in incarichi}.values())

    def collegio(self) -> Collegio:
        """Incaricati all'Organizzazione; se entrambi i posti sono vacanti, Responsabili regionali."""
        titolari = self._titolari(TipoIncarico.IRO)
        if titolari:
            return Collegio("IRO", "Incaricati regionali all'Organizzazione", titolari)
        return Collegio("RR", "Responsabili regionali", self._titolari(TipoIncarico.RR))

    def _deleganti(self, utente: Any, organo: str) -> set[int]:
        oggi = timezone.localdate()
        deleghe = utente.ruoli.attivi(oggi).filter(tipo=organo, origine=Ruolo.Origine.DELEGA)
        return set(
            Ruolo.objects.attivi(oggi)
            .filter(deleghe__in=deleghe, tipo=organo, utente__capo__isnull=False)
            .values_list("utente__capo_id", flat=True)
        )

    def titolare_per(self, utente: Any, collegio: Collegio) -> Titolare | None:
        capo = self.capo_id(utente)
        for titolare in collegio.titolari:
            if titolare.capo_id == capo:
                return titolare
        if not getattr(utente, "is_authenticated", False) or not utente.is_active:
            return None
        deleganti = self._deleganti(utente, collegio.organo)
        return next((t for t in collegio.titolari if t.capo_id in deleganti), None)

    # --- Persone ------------------------------------------------------------------------

    def persona(self, chiave: str) -> Persona | None:
        tipo, _, pk = chiave.partition("-")
        if not pk.isdecimal() or len(pk) > 18:
            return None
        if tipo == "capo":
            capo = Capo.objects.filter(pk=pk, anonimizzato_il=None).first()
            return _persona(capo) if capo else None
        if tipo == "esterno":
            esterno = BeneficiarioEsterno.objects.filter(pk=pk, anonimizzato_il=None).first()
            return Persona(f"esterno-{esterno.pk}", str(esterno), "non socio") if esterno else None
        return None

    def cerca_capi(self, testo: str) -> list[Persona]:
        trovati = Capo.objects.attivi().cerca(testo)
        return [_persona(c) for c in trovati[:LIMITE]]

    def cerca_beneficiari(self, testo: str) -> list[Persona]:
        esterni = BeneficiarioEsterno.objects.filter(attivo=True, anonimizzato_il=None)
        for parola in testo.split():
            esterni = esterni.filter(cognome__icontains=parola) | esterni.filter(
                nome__icontains=parola
            )
        return self.cerca_capi(testo) + [
            Persona(f"esterno-{e.pk}", str(e), "non socio") for e in esterni[:LIMITE]
        ]

    def crea_esterno(self, dati: dict[str, str], utente: Any) -> Persona:
        esterno = BeneficiarioEsterno(**dati)
        esterno.full_clean()
        esterno.save()
        registra("esterno.creato", esterno, utente=utente, descrizione="Beneficiario registrato")
        return Persona(f"esterno-{esterno.pk}", str(esterno), "non socio")

    def email_di(self, persona: Persona) -> str:
        tipo, _, pk = persona.chiave.partition("-")
        modello = Capo if tipo == "capo" else BeneficiarioEsterno
        return modello.objects.values_list("email", flat=True).get(pk=pk)

    def codice_fiscale(self, nota: Any) -> str:
        return (nota.capo or nota.esterno).codice_fiscale

    def salva_codice_fiscale(self, esterno_id: int, codice: str) -> None:
        esterno = BeneficiarioEsterno.objects.select_for_update().get(pk=esterno_id)
        if esterno.codice_fiscale:
            raise ValidationError(
                "Il codice fiscale c'è già: per cambiarlo scrivi alla segreteria."
            )
        esterno.codice_fiscale = codice
        esterno.save(update_fields=["codice_fiscale"])
        registra(
            "esterno.codice_fiscale", esterno, descrizione="Codice fiscale scritto con il link"
        )

    def email_segreteria(self) -> str:
        return Impostazioni.corrente().email_segreteria

    def gruppo(self, capo_id: int) -> str:
        return _gruppo(Capo.objects.get(pk=capo_id))

    def incarichi(self, capo_id: int) -> list[str]:
        attivi = Incarico.objects.attivi(timezone.localdate()).filter(capo=capo_id)
        return list(dict.fromkeys(attivi.values_list("tipo__nome", flat=True)))

    # --- Eventi e centri ----------------------------------------------------------------

    def eventi(self) -> Any:
        return Evento.objects.filter(unito_a=None)

    def crea_evento(self, dati: dict[str, Any], utente: Any) -> Evento:
        """Un evento della segreteria nasce già convalidato."""
        try:
            if self.e_segreteria(utente):
                return eventi.salva_evento(None, dati, [], utente=utente)
            return eventi.crea_provvisorio(utente=utente, **dati)
        except eventi.RegolaViolata as errore:
            raise ValidationError(str(errore)) from None

    def centri(self) -> Any:
        return CentroDiCosto.objects.filter(attivo=True)

    def conto_centro(self, centro_id: int, anno: int) -> Any:
        return situazione(centro_id, anno)

    # --- Avvisi e file ------------------------------------------------------------------

    def avvisa(
        self, utenti: Iterable[Any], titolo: str, testo: str, url: str, modello: str
    ) -> None:
        """Il testo completo va solo nell'email: la notifica push si legge a schermo bloccato."""
        breve = "Apri Timone per vedere i dettagli."
        avvisa(utenti, Avviso(titolo, breve, url, modello, {"testo": testo}))

    def utente_del_capo(self, capo_id: int) -> Any:
        return User.objects.filter(capo=capo_id).first()

    def utenti_collegio(self, collegio: Collegio) -> list[Any]:
        return list(User.objects.filter(capo__in=[t.capo_id for t in collegio.titolari]))

    def capi_non_piu_censiti(self) -> Any:
        return scaduti()

    def _con_ruolo(self, tipo: str) -> list[User]:
        ruoli = Ruolo.objects.attivi().filter(tipo=tipo)
        return list(User.objects.filter(is_active=True, ruoli__in=ruoli).distinct())

    def utenti_segreteria(self) -> list[Any]:
        return [permessi.fuori_sessione(u) for u in self._con_ruolo(Ruolo.Tipo.SEGRETERIA)]

    def riceve_avvisi_di_segreteria(self, utente: Any) -> bool:
        """Chi ha lasciato la segreteria o ha il ruolo sospeso non riceve più email di gestione."""
        riletto = User.objects.filter(pk=utente.pk).first()
        return riletto is not None and permessi.e_segreteria(permessi.fuori_sessione(riletto))

    def utenti_che_autorizzano(self) -> list[Any]:
        collegio = self.collegio()
        if not collegio.titolari:
            return [permessi.fuori_sessione(u) for u in self._con_ruolo(Ruolo.Tipo.ADMIN)]
        # Il ruolo da solo non basta: conta chi può firmare oggi, per sé o per delega
        candidati = {u.pk: u for u in self.utenti_collegio(collegio)}
        candidati |= {u.pk: u for u in self._con_ruolo(collegio.organo)}
        return [
            permessi.fuori_sessione(u) for u in candidati.values() if self.titolare_per(u, collegio)
        ]

    def servi_file(self, file: Any, nome: str, tipo: str) -> HttpResponseBase:
        return rispondi(file, tipo, nome=nome)
