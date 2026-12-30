"""Giustificativi (D-21): controlli e conversione. I PDF non si modificano mai."""

import io
from typing import Any

import pillow_heif
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from PIL import Image, ImageOps
from pypdf import PdfReader

pillow_heif.register_heif_opener()

MAX_BYTE = 10 * 1024 * 1024
MAX_PER_RIGA = 10
MAX_LATO = 2000
MAX_PIXEL = 64_000_000  # oltre, un file di pochi kilobyte occuperebbe troppa memoria
QUALITA = 85
FORMATI = ("JPEG", "PNG", "HEIF")


def e_pdf(contenuto: bytes) -> bool:
    return contenuto[:5] == b"%PDF-"


def _controlla_pdf(contenuto: bytes) -> None:
    """Un PDF illeggibile o con password non si potrebbe mettere in coda a quello della nota."""
    try:
        lettore = PdfReader(io.BytesIO(contenuto))
        leggibile = not lettore.is_encrypted and len(lettore.pages) > 0
    except Exception:  # pypdf solleva errori di molti tipi sui file rovinati
        leggibile = False
    if not leggibile:
        raise ValidationError(
            "Il PDF è rovinato o protetto da password: carica una copia leggibile."
        )


def _in_jpeg(contenuto: bytes) -> bytes:
    try:
        with Image.open(io.BytesIO(contenuto), formats=FORMATI) as aperta:
            if aperta.width * aperta.height > MAX_PIXEL:
                raise ValidationError("La foto è troppo grande: riducila o scattala di nuovo.")
            immagine: Image.Image = ImageOps.exif_transpose(aperta)
            immagine.thumbnail((MAX_LATO, MAX_LATO))
            if immagine.mode in ("RGBA", "LA", "P", "PA"):  # trasparenza su bianco, non su nero
                con_alfa = immagine.convert("RGBA")
                immagine = Image.new("RGB", con_alfa.size, "white")
                immagine.paste(con_alfa, mask=con_alfa.getchannel("A"))
            elif immagine.mode != "RGB":
                immagine = immagine.convert("RGB")
            uscita = io.BytesIO()
            immagine.save(uscita, format="JPEG", quality=QUALITA)
    except ValidationError:
        raise
    except Exception:  # file che si spaccia per immagine, rovinato o troppo grande da aprire
        raise ValidationError(
            "Formato non ammesso: carica una foto (JPEG, PNG, HEIC) o un PDF."
        ) from None
    return uscita.getvalue()


def prepara(file: Any) -> tuple[ContentFile, str, str]:
    """(contenuto, nome da mostrare, tipo). Il nome sul disco non dice nulla del contenuto."""
    if file.size is None or file.size > MAX_BYTE:
        raise ValidationError("Il file supera i 10 MB.")
    contenuto = file.read()
    base = str(file.name or "giustificativo").rsplit("/", 1)[-1].rsplit(".", 1)[0][:140]
    if e_pdf(contenuto):
        _controlla_pdf(contenuto)
        estensione, tipo = "pdf", "application/pdf"
    else:
        contenuto = _in_jpeg(contenuto)
        estensione, tipo = "jpg", "image/jpeg"
    return (
        ContentFile(contenuto, name=f"giustificativo.{estensione}"),
        f"{base or 'giustificativo'}.{estensione}",
        tipo,
    )
