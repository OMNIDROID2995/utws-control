#!/usr/bin/env python3
"""Erzeugt die Bild-Assets der Android-App.

Eigene Zeichnungen ohne fremde Marken oder Fotos:
  artwork/device.svg -> app/src/main/res/drawable-nodpi/amplifier.webp
  artwork/icon.svg   -> app/src/main/res/mipmap-*/ic_launcher_{foreground,monochrome}.png

Aufruf:  python3 tools/prepare_assets.py
Braucht Pillow und rsvg-convert.
"""
import io
import subprocess
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
RES = ROOT / "app/src/main/res"
ARTWORK = ROOT / "artwork"
PHOTO_SIZE = (642, 512)


# ------------------------------------------------------------------- App-Icon

MASTER = 1024  # entspricht 108 dp; die sichere Zone ist der Kreis mit 66 dp ≈ 626 px

def render_svg(body: str, size: int) -> Image.Image:
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" viewBox="0 0 {MASTER} {MASTER}">{body}</svg>'
    png = subprocess.run(["rsvg-convert", "-f", "png"], input=svg.encode(), capture_output=True, check=True).stdout
    return Image.open(io.BytesIO(png)).convert("RGBA")


def render_file(svg: str, width: int) -> Image.Image:
    png = subprocess.run(["rsvg-convert", "-f", "png", "-w", str(width)], input=svg.encode(), capture_output=True, check=True).stdout
    return Image.open(io.BytesIO(png)).convert("RGBA")


def public_amplifier() -> Image.Image:
    return render_file((ARTWORK / "device.svg").read_text(encoding="utf-8"), PHOTO_SIZE[0])


def public_icon_layers() -> tuple[Image.Image, Image.Image]:
    """Motiv aus `icon.svg` ohne die Scheibe; Android zeigt davon die mittleren 72 von 108 dp."""
    svg = (ARTWORK / "icon.svg").read_text(encoding="utf-8")
    motif = svg[svg.index('<g id="motif">'):svg.rindex("</svg>")]
    scale = 683 / 936  # Durchmesser der Scheibe in der Zeichnung -> sichtbarer Bereich
    shift = MASTER / 2 * (1 - scale)
    foreground = render_svg(f'<g transform="translate({shift},{shift}) scale({scale})">{motif}</g>', MASTER)
    mono = Image.new("RGBA", foreground.size, (255, 255, 255, 0))
    mono.putalpha(foreground.getchannel("A"))
    return foreground, mono


DENSITIES = {"mdpi": 108, "hdpi": 162, "xhdpi": 216, "xxhdpi": 324, "xxxhdpi": 432}


def write(res: Path, amplifier: Image.Image, layers: tuple[Image.Image, Image.Image]) -> None:
    (res / "drawable-nodpi").mkdir(parents=True, exist_ok=True)
    amplifier.save(res / "drawable-nodpi/amplifier.webp", quality=92, method=6, exact=True)
    foreground, mono = layers
    for name, px in DENSITIES.items():
        folder = res / f"mipmap-{name}"
        folder.mkdir(parents=True, exist_ok=True)
        foreground.resize((px, px), Image.LANCZOS).save(folder / "ic_launcher_foreground.png", optimize=True)
        mono.resize((px, px), Image.LANCZOS).save(folder / "ic_launcher_monochrome.png", optimize=True)
    print("Assets geschrieben:", res.relative_to(ROOT))


def main() -> None:
    write(RES, public_amplifier(), public_icon_layers())


if __name__ == "__main__":
    main()
