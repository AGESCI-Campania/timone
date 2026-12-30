"""Risposta con un file privato (A-06), da usare solo dopo il controllo dei permessi."""

from urllib.parse import quote

from django.conf import settings
from django.db.models.fields.files import FieldFile
from django.http import FileResponse, HttpResponse
from django.http.response import HttpResponseBase


def servi(file: FieldFile, nome: str, tipo: str = "application/pdf") -> HttpResponseBase:
    """In produzione lo consegna l'nginx interno (location /protetti/); in sviluppo Django."""
    risposta: HttpResponseBase
    if settings.DIETRO_PROXY:
        risposta = HttpResponse(content_type=tipo)
        risposta["X-Accel-Redirect"] = "/protetti/" + quote(file.name or "")
        risposta["Content-Disposition"] = f'attachment; filename="{nome}"'
    else:
        risposta = FileResponse(
            file.open("rb"), as_attachment=True, filename=nome, content_type=tipo
        )
    risposta["Cache-Control"] = "private, no-store"
    return risposta
