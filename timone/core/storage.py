"""Storage dei file privati (A-06): giustificativi e PDF, senza URL pubblico."""

from django.core.files.storage import FileSystemStorage


class StoragePrivato(FileSystemStorage):
    def url(self, name: str | None) -> str:
        # Senza base_url FileSystemStorage userebbe MEDIA_URL
        raise NotImplementedError("I file privati non hanno un URL pubblico.")
