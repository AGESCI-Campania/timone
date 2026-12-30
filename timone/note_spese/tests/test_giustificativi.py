"""Giustificativi (D-21)."""

import io

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.storage import default_storage
from PIL import Image
from pypdf import PdfWriter

from timone.note_spese import compilazione, giustificativi

from .conftest import categoria, file, immagine, pdf_vuoto


def test_il_pdf_resta_intatto():
    contenuto = pdf_vuoto(2)
    preparato, nome, tipo = giustificativi.prepara(file(contenuto, "Fattura è.PDF"))
    assert preparato.read() == contenuto and (nome, tipo) == ("Fattura è.pdf", "application/pdf")


@pytest.mark.parametrize(("formato", "modo"), [("JPEG", "RGB"), ("PNG", "RGBA"), ("HEIF", "RGB")])
def test_le_foto_diventano_jpeg_fino_a_2000_punti(formato, modo):
    preparato, nome, tipo = giustificativi.prepara(
        file(immagine(formato, (3000, 1500), modo), "foto.x")
    )
    risultato = Image.open(io.BytesIO(preparato.read()))
    assert (risultato.format, risultato.size) == ("JPEG", (2000, 1000))
    assert (nome, tipo) == ("foto.jpg", "image/jpeg")


def test_foto_piccola_non_ingrandita():
    preparato, _, _ = giustificativi.prepara(file(immagine(lati=(60, 40))))
    assert Image.open(io.BytesIO(preparato.read())).size == (60, 40)


def _con_password() -> bytes:
    scrittore = PdfWriter()
    scrittore.add_blank_page(10, 10)
    scrittore.encrypt("x", algorithm="RC4-128")
    uscita = io.BytesIO()
    scrittore.write(uscita)
    return uscita.getvalue()


@pytest.mark.parametrize(
    "contenuto",
    [b"testo qualunque", b"%PDF-1.7 rovinato", immagine("GIF"), _con_password(), b"<svg/>"],
)
def test_file_rifiutati(contenuto):
    with pytest.raises(ValidationError):
        giustificativi.prepara(file(contenuto))


def test_immagine_enorme_rifiutata(monkeypatch):
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 100)
    with pytest.raises(ValidationError):
        giustificativi.prepara(file(immagine(lati=(60, 40))))


def test_oltre_10_mb():
    with pytest.raises(ValidationError):
        giustificativi.prepara(file(b"%PDF-" + b"0" * giustificativi.MAX_BYTE))


def test_un_file_copre_piu_righe_e_si_elimina_con_l_ultima(
    crea_nota, capo, django_capture_on_commit_callbacks
):
    nota = crea_nota(capo)
    prima = nota.righe.get()
    seconda = compilazione.salva_spesa(
        nota, capo, categoria=categoria("parcheggio"), data=prima.data, importo=5
    )
    allegato = compilazione.carica(nota, capo, file(), [prima, seconda])
    compilazione.elimina_riga(prima, capo)
    assert list(nota.allegati.all()) == [allegato]  # quello che copriva solo la prima non c'è più
    with django_capture_on_commit_callbacks(execute=True):
        compilazione.elimina_riga(seconda, capo)
    assert not nota.allegati.exists() and not default_storage.exists(allegato.file.name)


def test_al_massimo_dieci_per_riga(crea_nota, capo, monkeypatch):
    monkeypatch.setattr(giustificativi, "MAX_PER_RIGA", 1)
    nota = crea_nota(capo)
    with pytest.raises(ValidationError):
        compilazione.carica(nota, capo, file(), [nota.righe.get()])


def test_solo_il_titolare_e_solo_righe_sue(crea_nota, capo, crea_utente):
    nota, altro = crea_nota(capo), crea_utente()
    with pytest.raises(PermissionDenied):
        compilazione.carica(nota, altro, file(), [nota.righe.get()])
    with pytest.raises(ValidationError):
        compilazione.carica(nota, capo, file(), [crea_nota(altro).righe.get()])
