"""Das Zeichen über den Ohrbügeln in der Startanimation: die drei goldenen Regler des Icons."""
from __future__ import annotations

from .easing import lerp, out, seg, spring

GOLD = (0xE9, 0xC4, 0x6A)
SLIDERS = ((396.4, 310.4), (512.0, 262.8), (627.6, 324.0))  # Mitte und Knopf der drei Regler
SLIDER_Y, SLIDER_HALF = 290.0, 59.5


def draw(snapshot, t: float, line, dot) -> None:
    """Zeichnet zum Zeitpunkt `t` in den Koordinaten von artwork/icon.svg; `line` und `dot` kommen von der Bühne."""
    for i, (x, knob) in enumerate(SLIDERS):
        start = 1.3 + i * 0.08
        if t <= start:
            continue
        half = SLIDER_HALF * out(seg(t, start, start + 0.3), 5)
        line(snapshot, [(x, SLIDER_Y - half), (x, SLIDER_Y + half)], 17, GOLD)
        k = seg(t, start, start + 0.6)
        dot(snapshot, x, lerp(SLIDER_Y, knob, spring(k, 1.6, 5)), 28.9 * min(1.0, 3 * k), GOLD)
