"""File privati (A-06): risposta ed eliminazione. Il controllo dei permessi lo fa la view, prima."""

from functools import partial
from typing import Any
from urllib.parse import quote

from django.conf import settings
from django.db import transaction
from django.http import FileResponse, HttpResponse
from django.http.response import HttpResponseBase
from django.utils.http import content_disposition_header


def elimina_file_dopo(file: Any) -> None:
    """Toglie il file dal disco solo se la transazione riesce."""
    if file:
        transaction.on_commit(partial(file.storage.delete, file.name))


def rispondi(
    file: Any,
    tipo: str,
    *,
    nome: str = "",
    allegato: bool = False,
    cache: str = "private, no-store",
) -> HttpResponseBase:
    """In produzione il file lo manda l'nginx interno (location /protetti/)."""
    risposta: HttpResponseBase
    if settings.DIETRO_PROXY:
        risposta = HttpResponse(content_type=tipo)
        risposta["X-Accel-Redirect"] = "/protetti/" + quote(file.name)
    else:
        risposta = FileResponse(file.open("rb"), content_type=tipo)
    if nome and (disposizione := content_disposition_header(allegato, nome)):
        risposta["Content-Disposition"] = disposizione
    risposta["Cache-Control"] = cache
    risposta["X-Content-Type-Options"] = "nosniff"
    return risposta
