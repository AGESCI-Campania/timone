#!/usr/bin/env python3
"""Genera le icone di Timone dai sorgenti approvati (specifica, D-69).

Uso, dalla root del repo:  uv run --with pillow python docs/icona/genera_icone.py
Serve `rsvg-convert` (pacchetto librsvg). Non ridisegnare le icone: si modificano solo qui.
"""

import base64
import subprocess
from io import BytesIO
from pathlib import Path

from PIL import Image

QUI = Path(__file__).resolve().parent
DESTINAZIONE = QUI.parents[1] / "static" / "timone" / "img" / "pwa"

VIOLA = "#462D7B"
ORO = "#FFCC1E"
RAGGI = "M50 20V80 M20 50H80 M28.8 28.8L71.2 71.2 M71.2 28.8L28.8 71.2"

# Versione dai 180 px in su: l'emblema ufficiale, non modificato, è il mozzo della ruota.
RUOTA_GRANDE = f"""<g fill="none" stroke="#FFFFFF" stroke-linecap="round">
    <path d="{RAGGI}" stroke-width="4.5"/>
    <path d="M50 17V10 M50 83V90 M17 50H10 M83 50H90 M73.3 26.7L78.3 21.7 M26.7 26.7L21.7 21.7 M26.7 73.3L21.7 78.3 M73.3 73.3L78.3 78.3" stroke-width="6.5"/>
    <circle cx="50" cy="50" r="31" stroke-width="5.5"/>
  </g>
  <circle cx="50" cy="50" r="21" fill="#FFFFFF"/>
  <image href="data:image/png;base64,{{emblema}}" x="38.6" y="34.47" width="22.8" height="31.06"/>"""

# Versione sotto i 180 px: mozzo dorato, senza emblema.
RUOTA_PICCOLA = f"""<g fill="none" stroke="{{tratto}}" stroke-linecap="round">
    <path d="{RAGGI}" stroke-width="5.5"/>
    <path d="M50 17V11 M50 83V89 M17 50H11 M83 50H89 M73.3 26.7L77.6 22.4 M26.7 26.7L22.4 22.4 M26.7 73.3L22.4 77.6 M73.3 73.3L77.6 77.6" stroke-width="8"/>
    <circle cx="50" cy="50" r="28" stroke-width="7.5"/>
  </g>
  <circle cx="50" cy="50" r="10" fill="{{mozzo}}"/>"""


def svg(contenuto: str, fondo: str = "") -> str:
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100" width="512" height="512" '
        f'role="img" aria-label="Timone">\n  {fondo}\n  {contenuto}\n</svg>\n'
    )


def png(sorgente: str, lato: int) -> Image.Image:
    dati = subprocess.run(
        ["rsvg-convert", "-w", str(lato), "-h", str(lato)],
        input=sorgente.encode(), capture_output=True, check=True,
    ).stdout
    return Image.open(BytesIO(dati)).convert("RGBA")


def main() -> None:
    DESTINAZIONE.mkdir(parents=True, exist_ok=True)
    emblema = base64.b64encode((QUI / "emblema-campania.png").read_bytes()).decode()
    grande = RUOTA_GRANDE.format(emblema=emblema)
    piccola = RUOTA_PICCOLA.format(tratto="#FFFFFF", mozzo=ORO)
    tondo = f'<rect width="100" height="100" rx="22" fill="{VIOLA}"/>'
    pieno = f'<rect width="100" height="100" fill="{VIOLA}"/>'
    # Maskable: disegno all'80%, dentro l'area sicura di Android.
    sicura = f'<g transform="translate(10 10) scale(0.8)">{grande}</g>'

    sorgenti = {
        "icona-timone-grande.svg": svg(grande, tondo),
        "icona-timone-piccola.svg": svg(piccola, tondo),
    }
    # Testata: la ruota piccola senza fondo, sulla striscia viola
    (DESTINAZIONE.parent / "logo-testata.svg").write_text(
        svg(piccola).replace("0 0 100 100", "5 5 90 90"), encoding="utf-8"
    )
    for nome, testo in sorgenti.items():
        (QUI / nome).write_text(testo, encoding="utf-8")
    (DESTINAZIONE / "icona.svg").write_text(svg(piccola, tondo), encoding="utf-8")

    def salva(sorgente: str, lato: int, nome: str, opaca: bool = False) -> None:
        immagine = png(sorgente, lato)
        (immagine.convert("RGB") if opaca else immagine).save(DESTINAZIONE / nome, optimize=True)

    for lato in (16, 32, 48, 64, 96):
        salva(svg(piccola, tondo), lato, f"icona-{lato}.png")
    for lato in (192, 512):
        salva(svg(grande, tondo), lato, f"icona-{lato}.png")
        salva(svg(sicura, pieno), lato, f"icona-maskable-{lato}.png", opaca=True)
    # iOS arrotonda da sé gli angoli e vuole un'immagine senza trasparenza.
    salva(svg(grande, pieno), 180, "apple-touch-icon.png", opaca=True)
    # Dashboard di Sestante: URL stabile, da usare senza hash.
    salva(svg(grande, tondo), 192, "icona-sestante.png")
    # Barra di stato di Android: solo la sagoma bianca conta.
    salva(svg(RUOTA_PICCOLA.format(tratto="#FFFFFF", mozzo="#FFFFFF")), 96, "badge-notifiche-96.png")

    favicon = [png(svg(piccola, tondo), lato) for lato in (16, 32, 48)]
    favicon[-1].save(
        DESTINAZIONE / "favicon.ico", sizes=[(16, 16), (32, 32), (48, 48)], append_images=favicon[:-1]
    )
    print(f"Icone generate in {DESTINAZIONE}")


if __name__ == "__main__":
    main()
