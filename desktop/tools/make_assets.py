#!/usr/bin/env python3
"""Erzeugt die Bild-Assets der Desktop-App.

Gerätebild und App-Icon kommen aus `../artwork/` (vorher `tools/prepare_assets.py` im Projektstamm
aufrufen), die symbolischen Icons entstehen hier.

Aufruf:  python3 tools/make_assets.py        (braucht Pillow und rsvg-convert)
"""
import math
import sys
from pathlib import Path

from PIL import Image

DESKTOP = Path(__file__).resolve().parent.parent
ROOT = DESKTOP.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(DESKTOP / "src"))
import prepare_assets as android  # noqa: E402
from utws5 import APP_ID  # noqa: E402

ICON_SIZES = (48, 64, 128, 256, 512)


def app_icon(size: int) -> Image.Image:
    return android.render_file((android.ARTWORK / "icon.svg").read_text(encoding="utf-8"), size)


# ------------------------------------------------------------------ symbolische Icons
#
# GTK und die GNOME Shell färben bei symbolischen Icons nur Füllflächen sicher um. Linien werden
# deshalb als Kette aus Rechtecken und Kreisen ausgegeben (alle im selben Umlaufsinn, damit sich
# überlappende Teile mit der Nonzero-Regel nicht gegenseitig aufheben).

def _cubic(p0, p1, p2, p3, steps=14):
    points = []
    for i in range(1, steps + 1):
        t = i / steps
        u = 1 - t
        points.append((
            u**3 * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t**3 * p3[0],
            u**3 * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t**3 * p3[1],
        ))
    return points


def _circle(cx, cy, r):
    return f"M{cx - r:.3f},{cy:.3f}a{r:.3f},{r:.3f} 0 1,1 {2 * r:.3f},0a{r:.3f},{r:.3f} 0 1,1 {-2 * r:.3f},0z"


def _thick_line(points, width):
    """Linienzug mit runden Enden und Ecken als gefüllter Pfad."""
    half = width / 2
    parts = [_circle(x, y, half) for x, y in points]
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        length = math.hypot(x1 - x0, y1 - y0)
        if length < 1e-6:
            continue
        nx, ny = -(y1 - y0) / length * half, (x1 - x0) / length * half
        quad = [(x0 + nx, y0 + ny), (x1 + nx, y1 + ny), (x1 - nx, y1 - ny), (x0 - nx, y0 - ny)]
        area = sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(quad, quad[1:] + quad[:1]))
        if area < 0:
            quad.reverse()
        parts.append("M" + "L".join(f"{x:.3f},{y:.3f}" for x, y in quad) + "z")
    return "".join(parts)


def _rect(x, y, w, h, r=0.0):
    r = min(r, w / 2, h / 2)
    if r <= 0:
        return f"M{x},{y}h{w}v{h}h{-w}z"
    return (f"M{x + r},{y}h{w - 2 * r}a{r},{r} 0 0,1 {r},{r}v{h - 2 * r}a{r},{r} 0 0,1 {-r},{r}"
            f"h{-(w - 2 * r)}a{r},{r} 0 0,1 {-r},{-r}v{-(h - 2 * r)}a{r},{r} 0 0,1 {r},{-r}z")


def _svg(path: str) -> str:
    return ('<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 16 16">'
            f'<path fill="#222222" d="{path}"/></svg>\n')


def earhooks_symbolic() -> str:
    """Die beiden Ohrbügel-Module aus dem App-Icon, auf 16 px gebracht."""
    scale = 15.0 / 276
    ox, oy = 0.5, (16 - 236 * scale) / 2 + 0.3

    def hook(mirror: bool) -> str:
        def tr(p):
            x = 276 - p[0] if mirror else p[0]
            return (ox + x * scale, oy + p[1] * scale)

        curve = [(106, 146)]
        for c in (((128, 114), (133, 80), (122, 52)), ((111, 23), (90, 8), (67, 8)), ((33, 8), (6, 32), (8, 63)), ((9, 79), (20, 89), (36, 94))):
            curve += _cubic(curve[-1], *c)
        return (
            _thick_line([tr(p) for p in curve], 22 * scale)
            + _thick_line([tr((46, 208)), tr((94, 158))], 50 * scale)
            + _circle(*tr((36, 94)), 15 * scale)
        )

    return _svg(hook(False) + hook(True))


def equalizer_symbolic() -> str:
    """Drei Schieberegler."""
    path = ""
    for x, knob in ((3.0, 9.5), (8.0, 4.0), (13.0, 11.0)):
        path += _rect(x - 0.75, 1.0, 1.5, 14.0, 0.75) + _circle(x, knob, 2.25)
    return _svg(path)


def ambient_symbolic() -> str:
    """Ein Punkt mit Schallwellen nach beiden Seiten: Umgebung kommt durch."""
    path = _circle(8, 8, 1.6)
    for radius in (4.0, 6.6):
        for side in (1, -1):
            arc = [(8 + side * radius * math.cos(a), 8 + radius * math.sin(a))
                   for a in (math.radians(-52 + 104 * i / 16) for i in range(17))]
            path += _thick_line(arc, 1.5)
    return _svg(path)


def write_images(amplifier: Path, hicolor: Path, data: Path, icon=app_icon) -> None:
    data.mkdir(parents=True, exist_ok=True)
    Image.open(amplifier).convert("RGBA").save(data / "amplifier.png", optimize=True)
    for size in ICON_SIZES:
        folder = hicolor / f"{size}x{size}/apps"
        folder.mkdir(parents=True, exist_ok=True)
        icon(size).save(folder / f"{APP_ID}.png", optimize=True)


def main() -> None:
    data = DESKTOP / "src/utws5/data"
    hicolor = DESKTOP / "data/icons/hicolor"
    write_images(android.RES / "drawable-nodpi/amplifier.webp", hicolor, data)
    symbolic = hicolor / "symbolic/apps"
    symbolic.mkdir(parents=True, exist_ok=True)
    (symbolic / f"{APP_ID}-symbolic.svg").write_text(earhooks_symbolic())

    # Icons, die nur die App selbst benutzt, liegen im Python-Paket.
    icons = data / "icons"
    icons.mkdir(exist_ok=True)
    (icons / "fiio-earhooks-symbolic.svg").write_text(earhooks_symbolic())
    (icons / "fiio-equalizer-symbolic.svg").write_text(equalizer_symbolic())
    (icons / "fiio-ambient-symbolic.svg").write_text(ambient_symbolic())
    print("Assets geschrieben:", ICON_SIZES)


if __name__ == "__main__":
    main()
