"""I link alle guide portano a titoli che esistono (issue 25)."""

import re
import unicodedata

from django.conf import settings
from django.urls import reverse

from timone.core import guide, impostazioni
from timone.core.collegamenti import COLLEGAMENTI

RADICE = settings.BASE_DIR


def _ancora_github(titolo):
    """Come GitHub: minuscole, via la punteggiatura, trattini al posto degli spazi."""
    return re.sub(r"[^\w\- ]", "", titolo.lower()).replace(" ", "-")


def _ancora_manuale(titolo):
    """Come Sphinx: senza accenti, e ogni gruppo di altri segni diventa un trattino."""
    semplice = unicodedata.normalize("NFKD", titolo).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", semplice).strip("-")


def _nei_template():
    for file in (RADICE / "templates").rglob("*.html"):
        yield from re.findall(r'{% guida "([^"]+)"', file.read_text())


def test_ogni_guida_porta_a_un_titolo_che_esiste():
    riferimenti = {
        *_nei_template(),
        *(c.guida for c in COLLEGAMENTI.values()),
        *(p.guida for p in impostazioni._PANNELLI.values()),
    }
    assert len(riferimenti) > 12
    for riferimento in riferimenti:
        nel_manuale = riferimento.startswith(guide.PREFISSO_MANUALE)
        pagina, _, ancora = riferimento.removeprefix(guide.PREFISSO_MANUALE).partition("#")
        file = RADICE / "manuale" / f"{pagina}.md" if nel_manuale else RADICE / "docs" / pagina
        crea = _ancora_manuale if nel_manuale else _ancora_github
        titoli = re.findall(r"^#+ (.+)$", file.read_text(), re.M)
        assert not ancora or ancora in {crea(t) for t in titoli}, riferimento


def test_ogni_impostazione_ha_la_sua_guida(crea_utente, entra):
    assert all(p.guida for p in impostazioni._PANNELLI.values())
    client = entra(crea_utente("ADMIN"))
    html = client.get(reverse("core:impostazioni")).content.decode()
    for pannello in impostazioni._PANNELLI.values():
        assert f'href="{guide.indirizzo(pannello.guida)}" target="_blank"' in html
    for voce in COLLEGAMENTI.values():
        pagina = client.get(reverse("core:collegamento", args=[voce.codice])).content.decode()
        assert guide.indirizzo(voce.guida) in pagina
    html = client.get(reverse("core:email")).content.decode()
    assert html.count(guide.TECNICHE + "email.md#") == 3
