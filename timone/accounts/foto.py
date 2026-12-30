"""Immagine del profilo da Sestante (contratto SSO § 5.1 e § 6 punto 7).

Il data-URI ricevuto si decodifica, si riduce e si ricodifica: nel file non resta niente
dell'originale (metadati, contenuti nascosti). Gli URL esterni (Gravatar) non si scaricano. Un
errore sull'immagine non blocca mai l'accesso.
"""

import base64
import hashlib
import io
import logging
from dataclasses import dataclass
from typing import Any

from django.core.files.base import ContentFile
from PIL import Image, ImageOps

from .models import User

log = logging.getLogger("timone.accessi")

FORMATI = {
    "image/jpeg": "JPEG",
    "image/png": "PNG",
    "image/webp": "WEBP",
    "image/gif": "GIF",
}
DIMENSIONE_MASSIMA = 512 * 1024
PIXEL_MASSIMI = 25_000_000
LATO = 256


@dataclass(frozen=True)
class FotoRicevuta:
    """`leggibile` False = manca la risposta `userinfo`: la foto che c'è non si tocca."""

    leggibile: bool = False
    data_uri: str = ""


def estrai(extra_data: Any) -> FotoRicevuta:
    """Legge `picture` da `userinfo` e ne toglie il data-URI, che altrimenti allauth salverebbe
    nel database (fino a 700 KB) con l'account."""
    userinfo = extra_data.get("userinfo") if isinstance(extra_data, dict) else None
    if not isinstance(userinfo, dict):
        return FotoRicevuta()
    valore = userinfo.get("picture")
    if isinstance(valore, str) and valore.startswith("data:"):
        del userinfo["picture"]
        return FotoRicevuta(True, valore)
    return FotoRicevuta(True)


def _decodifica(data_uri: str) -> bytes:
    intestazione, _, dati = data_uri.partition(",")
    tipo = intestazione.removeprefix("data:").removesuffix(";base64")
    if not intestazione.endswith(";base64") or tipo not in FORMATI:
        raise ValueError("tipo non ammesso")
    if len(dati) > DIMENSIONE_MASSIMA * 4 // 3 + 4:
        raise ValueError("troppo grande")
    contenuto = base64.b64decode(dati, validate=True)
    if len(contenuto) > DIMENSIONE_MASSIMA:
        raise ValueError("troppo grande")
    with Image.open(io.BytesIO(contenuto), formats=[FORMATI[tipo]]) as originale:
        if originale.width * originale.height > PIXEL_MASSIMI:
            raise ValueError("troppi pixel")
        immagine = ImageOps.fit(ImageOps.exif_transpose(originale).convert("RGB"), (LATO, LATO))
    uscita = io.BytesIO()
    immagine.save(uscita, "JPEG", quality=85)
    return uscita.getvalue()


def allinea(utente: User, foto: FotoRicevuta) -> None:
    if not foto.leggibile:
        return
    try:
        impronta = hashlib.sha256(foto.data_uri.encode()).hexdigest() if foto.data_uri else ""
        if impronta == utente.foto_impronta:
            return
        contenuto = _decodifica(foto.data_uri) if foto.data_uri else b""
        if utente.foto:
            utente.foto.delete(save=False)
        if contenuto:
            utente.foto.save(f"{utente.pk}.jpg", ContentFile(contenuto), save=False)
        utente.foto_impronta = impronta
        utente.save(update_fields=["foto", "foto_impronta"])
    except Exception as errore:
        log.warning("Foto non allineata (utente %s): %s", utente.pk, type(errore).__name__)
