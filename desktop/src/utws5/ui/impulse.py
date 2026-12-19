"""Impulsantwort eines DAC-Tiefpassfilters als kleine Kurve (schematisch)."""
from __future__ import annotations

import json
from pathlib import Path

import cairo
from gi.repository import Adw, Gtk

from ..i18n import _

_DATA = Path(__file__).resolve().parent.parent / "data" / "dac_filters.json"
_curves: dict | None = None


def curves() -> dict:
    global _curves
    if _curves is None:
        _curves = json.loads(_DATA.read_text(encoding="utf-8"))
    return _curves


class ImpulseGraph(Gtk.DrawingArea):
    """Zeichnet die Kurve `index` aus dac_filters.json: Nulllinie, dezentes Raster, Linie in Akzentfarbe."""

    def __init__(self, index: int) -> None:
        super().__init__(hexpand=True)
        data = curves()
        self._values: list[float] = data["curves"][index]
        self._span: int = data["span"]
        self._active = False
        self.set_content_height(104)
        self.set_content_width(220)
        self.set_draw_func(self._draw)
        self.update_property([Gtk.AccessibleProperty.LABEL], [_("Impulsantwort (schematisch)")])
        style = Adw.StyleManager.get_default()
        style.connect("notify::accent-color", lambda *_a: self.queue_draw())
        style.connect("notify::dark", lambda *_a: self.queue_draw())

    def set_active(self, active: bool) -> None:
        if active != self._active:
            self._active = active
            self.queue_draw()

    def _draw(self, _area, cr: cairo.Context, width: int, height: int) -> None:
        fg = self.get_color()
        accent = Adw.StyleManager.get_default().get_accent_color_rgba()
        left, right, top, bottom = 8.0, 8.0, 8.0, 20.0
        w, h = max(1.0, width - left - right), max(1.0, height - top - bottom)
        low, high = min(self._values), max(self._values)

        def x_of(samples: float) -> float:
            return left + samples / self._span * w

        def y_of(value: float) -> float:
            return top + (high - value) / (high - low) * h

        cr.set_line_width(1.0)
        cr.select_font_face("sans-serif", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
        cr.set_font_size(9.5)
        # Die Zeitachse läuft immer von links nach rechts, auch in Sprachen mit anderer Leserichtung.
        for samples in range(0, self._span + 1, 10):
            x = round(x_of(samples)) + 0.5
            cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.09)
            cr.move_to(x, top)
            cr.line_to(x, top + h)
            cr.stroke()
            text = str(samples)
            extents = cr.text_extents(text)
            cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.5)
            cr.move_to(min(max(x - extents.width / 2, left), left + w - extents.width), top + h + 14)
            cr.show_text(text)
        zero = round(y_of(0.0)) + 0.5
        cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.24)
        cr.move_to(left, zero)
        cr.line_to(left + w, zero)
        cr.stroke()

        color = accent if self._active else fg
        step = w / (len(self._values) - 1)
        cr.new_path()
        cr.move_to(left, zero)
        for i, value in enumerate(self._values):
            cr.line_to(left + i * step, y_of(value))
        cr.line_to(left + w, zero)
        cr.close_path()
        cr.set_source_rgba(color.red, color.green, color.blue, 0.14 if self._active else 0.06)
        cr.fill()
        cr.set_line_width(1.8)
        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        cr.set_source_rgba(color.red, color.green, color.blue, 1.0 if self._active else 0.6)
        for i, value in enumerate(self._values):
            (cr.move_to if i == 0 else cr.line_to)(left + i * step, y_of(value))
        cr.stroke()
