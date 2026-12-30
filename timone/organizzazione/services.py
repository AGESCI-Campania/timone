"""Zone, nomi equivalenti e gruppi (D-13). I confronti sono esatti, mai per somiglianza."""

from typing import Any

from django.db import models, transaction

from timone.core.storico import registra

from .models import AliasZona, Gruppo, Zona, normalizza


class StrutturaNonValida(Exception):
    """Il messaggio è per l'utente."""


def zona_dal_nome(nome: str) -> Zona | None:
    """La zona con quel nome o nome equivalente."""
    cercato = normalizza(nome)
    alias = AliasZona.objects.select_related("zona").filter(nome=cercato).first()
    if alias:
        return alias.zona
    return next((z for z in Zona.objects.all() if normalizza(z.nome) == cercato), None)


def _pulito(nome: str) -> str:
    nome = " ".join(nome.split())
    if not normalizza(nome):
        raise StrutturaNonValida("Scrivi il nome.")
    return nome


@transaction.atomic
def crea_zona(nome: str, utente: Any) -> Zona:
    nome = _pulito(nome)
    esistente = zona_dal_nome(nome)
    if esistente:
        raise StrutturaNonValida(f"Questo nome indica già la zona «{esistente}».")
    zona = Zona.objects.create(nome=nome)
    registra("zona.creata", zona, utente=utente, descrizione=f"Creata «{nome}»")
    return zona


@transaction.atomic
def modifica_zona(zona: Zona, nome: str, attiva: bool, utente: Any) -> Zona:
    """Il nome vecchio diventa equivalente: BuonaStrada continua a usarlo."""
    zona = Zona.objects.select_for_update().get(pk=zona.pk)
    nome, prima = _pulito(nome), zona.nome
    esistente = zona_dal_nome(nome)
    if esistente and esistente != zona:
        raise StrutturaNonValida(f"Questo nome indica già la zona «{esistente}».")
    if normalizza(nome) != normalizza(prima):
        zona.alias.filter(nome=normalizza(nome)).delete()
        zona.alias.create(nome=prima)
    if (nome, attiva) != (prima, zona.attiva):
        zona.nome, zona.attiva = nome, attiva
        zona.save()
        registra(
            "zona.modificata",
            zona,
            utente=utente,
            descrizione=f"Da «{prima}» a «{nome}», {'in uso' if attiva else 'non in uso'}",
        )
    return zona


@transaction.atomic
def aggiungi_alias(zona: Zona, nome: str, utente: Any) -> AliasZona:
    nome = _pulito(nome)
    esistente = zona_dal_nome(nome)
    if esistente:
        raise StrutturaNonValida(f"Questo nome indica già la zona «{esistente}».")
    alias = AliasZona.objects.create(zona=zona, nome=nome)
    registra("zona.nome_equivalente", zona, utente=utente, descrizione=f"Aggiunto «{alias.nome}»")
    return alias


@transaction.atomic
def togli_alias(alias: AliasZona, utente: Any) -> None:
    registra(
        "zona.nome_equivalente", alias.zona, utente=utente, descrizione=f"Tolto «{alias.nome}»"
    )
    alias.delete()


@transaction.atomic
def unisci_zone(da: Zona, a: Zona, utente: Any) -> Zona:
    """Una zona creata due volte con nomi diversi: gruppi e nomi passano a quella che resta."""
    if da == a:
        raise StrutturaNonValida("Scegli un'altra zona.")
    da.gruppi.update(zona=a)
    da.alias.update(zona=a)
    nome = da.nome
    try:
        da.delete()
    except models.ProtectedError:
        raise StrutturaNonValida(
            f"«{nome}» è usata anche da altre parti di Timone e non si può unire."
        ) from None
    AliasZona.objects.create(zona=a, nome=nome)
    registra("zona.unita", a, utente=utente, descrizione=f"Unita la zona «{nome}»")
    return a


@transaction.atomic
def modifica_gruppo(gruppo: Gruppo, attivo: bool, utente: Any) -> Gruppo:
    """Nome e zona arrivano dall'import: qui si dice solo se il gruppo esiste ancora."""
    if gruppo.attivo != attivo:
        gruppo.attivo = attivo
        gruppo.save()
        registra(
            "gruppo.modificato",
            gruppo,
            utente=utente,
            descrizione="In uso" if attivo else "Non in uso",
        )
    return gruppo
