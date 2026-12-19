"""Die EQ-Kurve: Frequenzgang aller Bänder mit ziehbaren Punkten."""
from __future__ import annotations

import math
from dataclasses import replace
from typing import Callable

import cairo
from gi.repository import Adw, Gdk, Gtk

from .. import peq
from ..i18n import _
from ..peq import PeqBand
from . import fmt

DB_RANGE = 15.0  # sichtbarer Bereich ±15 dB, die Bänder reichen bis ±12
FREQ_MIN, FREQ_MAX = 20.0, 20000.0
GRID_FREQUENCIES = (20, 50, 100, 200, 500, 1000, 2000, 5000, 10000, 20000)
HANDLE_RADIUS = 11.0
POINTS = 220


class EqGraph(Gtk.DrawingArea):
    def __init__(
        self,
        on_band_changed: Callable[[int, PeqBand], None] = lambda index, band: None,
        on_select: Callable[[int], None] = lambda index: None,
        interactive: bool = True,
    ) -> None:
        super().__init__(hexpand=True, vexpand=True, focusable=interactive)
        self._on_band_changed = on_band_changed
        self._on_select = on_select
        self._bands: tuple[PeqBand, ...] = ()
        self._preamp = 0.0
        self._selected = 0
        self._editable = True
        self._interactive = interactive
        self._drag_index: int | None = None
        self._drag_origin = (0.0, 0.0)
        self._cache_key = None
        self._cache: list[float] = []
        self._frequencies = peq.log_frequencies(POINTS)
        self.set_draw_func(self._draw)
        self.set_content_height(120 if not interactive else 200)
        self.update_property([Gtk.AccessibleProperty.LABEL], [_("Frequenzgang des Equalizers")])
        Adw.StyleManager.get_default().connect("notify::accent-color", lambda *_: self.queue_draw())
        Adw.StyleManager.get_default().connect("notify::dark", lambda *_: self.queue_draw())

        if interactive:
            drag = Gtk.GestureDrag()
            drag.connect("drag-begin", self._drag_begin)
            drag.connect("drag-update", self._drag_update)
            drag.connect("drag-end", self._drag_end)
            self.add_controller(drag)
            motion = Gtk.EventControllerMotion()
            motion.connect("motion", self._motion)
            self.add_controller(motion)
            scroll = Gtk.EventControllerScroll.new(Gtk.EventControllerScrollFlags.VERTICAL | Gtk.EventControllerScrollFlags.DISCRETE)
            scroll.connect("scroll", self._scroll)
            self.add_controller(scroll)
            keys = Gtk.EventControllerKey()
            keys.connect("key-pressed", self._key)
            self.add_controller(keys)

    # ----------------------------------------------------------------------- Zustand

    def set_state(self, bands, preamp: float, selected: int = 0, editable: bool = True) -> None:
        bands = tuple(bands)
        state = (bands, preamp, selected, editable)
        if state == (self._bands, self._preamp, self._selected, self._editable):
            return
        self._bands, self._preamp, self._selected, self._editable = state
        self.queue_draw()

    # --------------------------------------------------------------------- Geometrie

    def _plot(self) -> tuple[float, float, float, float]:
        """x, y, Breite, Höhe der Zeichenfläche ohne Achsenbeschriftung."""
        left, right, top, bottom = (40.0, 14.0, 12.0, 24.0) if self._interactive else (6.0, 6.0, 6.0, 6.0)
        return left, top, max(1.0, self.get_width() - left - right), max(1.0, self.get_height() - top - bottom)

    def _x(self, hz: float) -> float:
        x, _, w, _ = self._plot()
        return x + w * math.log(hz / FREQ_MIN) / math.log(FREQ_MAX / FREQ_MIN)

    def _y(self, db: float) -> float:
        _, y, _, h = self._plot()
        return y + h * (0.5 - db / (2 * DB_RANGE))

    def _hz(self, px: float) -> float:
        x, _, w, _ = self._plot()
        return FREQ_MIN * (FREQ_MAX / FREQ_MIN) ** min(1.0, max(0.0, (px - x) / w))

    def _db(self, py: float) -> float:
        _, y, _, h = self._plot()
        return (0.5 - (py - y) / h) * 2 * DB_RANGE

    def _handle_at(self, px: float, py: float) -> int | None:
        best, best_distance = None, HANDLE_RADIUS + 7.0
        for index, band in enumerate(self._bands):
            distance = math.hypot(self._x(band.freq) - px, self._y(band.gain) - py)
            # Bei gleichem Abstand gewinnt das ausgewählte Band (liegt oben).
            if distance < best_distance or (distance == best_distance and index == self._selected):
                best, best_distance = index, distance
        return best

    # -------------------------------------------------------------------- Bedienung

    def _drag_begin(self, gesture: Gtk.GestureDrag, x: float, y: float) -> None:
        self.grab_focus()
        index = self._handle_at(x, y)
        if index is None:
            gesture.set_state(Gtk.EventSequenceState.DENIED)
            return
        self._on_select(index)
        if not self._editable:
            gesture.set_state(Gtk.EventSequenceState.DENIED)
            return
        gesture.set_state(Gtk.EventSequenceState.CLAIMED)
        self._drag_index = index
        band = self._bands[index]
        # Versatz zwischen Zeiger und Punktmitte merken, damit der Punkt beim Anfassen nicht springt.
        self._drag_origin = (self._x(band.freq) - x, self._y(band.gain) - y)

    def _drag_update(self, gesture: Gtk.GestureDrag, dx: float, dy: float) -> None:
        index = self._drag_index
        if index is None or index >= len(self._bands):
            return
        _, start_x, start_y = gesture.get_start_point()
        px = start_x + dx + self._drag_origin[0]
        py = start_y + dy + self._drag_origin[1]
        band = self._bands[index]
        shift = bool(gesture.get_current_event_state() & Gdk.ModifierType.SHIFT_MASK)
        changed = replace(
            band,
            # Mit Umschalt nur den Gain ändern, die Frequenz bleibt stehen.
            freq=band.freq if shift else fmt.snap_frequency(self._hz(px)),
            gain=round(max(-peq.GAIN_MAX, min(peq.GAIN_MAX, self._db(py))), 1),
        ).normalized()
        if changed != band:
            self._on_band_changed(index, changed)

    def _drag_end(self, *_args) -> None:
        self._drag_index = None

    def _motion(self, _controller, x: float, y: float) -> None:
        over = self._handle_at(x, y) is not None
        self.set_cursor_from_name(("grab" if self._editable else "pointer") if over else None)

    def _scroll(self, _controller, _dx: float, dy: float) -> bool:
        """Mausrad über der Kurve ändert die Güte des ausgewählten Bandes."""
        if not self._editable or not 0 <= self._selected < len(self._bands):
            return False
        band = self._bands[self._selected]
        factor = 1.08 if dy < 0 else 1 / 1.08
        changed = replace(band, q=band.q * factor).normalized()
        if changed.q == band.q:
            changed = replace(band, q=band.q + (0.01 if dy < 0 else -0.01)).normalized()
        if changed != band:
            self._on_band_changed(self._selected, changed)
        return True

    def _key(self, _controller, keyval: int, _keycode: int, state: Gdk.ModifierType) -> bool:
        if not self._bands:
            return False
        if keyval in (Gdk.KEY_Tab, Gdk.KEY_ISO_Left_Tab):
            return False
        index = self._selected
        band = self._bands[index]
        coarse = bool(state & Gdk.ModifierType.SHIFT_MASK)
        if keyval in (Gdk.KEY_Page_Down, Gdk.KEY_Page_Up):
            self._on_select((index + (1 if keyval == Gdk.KEY_Page_Down else -1)) % len(self._bands))
            return True
        if not self._editable:
            return False
        if keyval in (Gdk.KEY_Up, Gdk.KEY_Down):
            step = (1.0 if coarse else 0.1) * (1 if keyval == Gdk.KEY_Up else -1)
            changed = replace(band, gain=band.gain + step)
        elif keyval in (Gdk.KEY_Left, Gdk.KEY_Right):
            step = fmt.frequency_step(band.freq) * (10 if coarse else 1) * (1 if keyval == Gdk.KEY_Right else -1)
            changed = replace(band, freq=band.freq + step)
        else:
            return False
        changed = changed.normalized()
        if changed != band:
            self._on_band_changed(index, changed)
        return True

    # ---------------------------------------------------------------------- Zeichnen

    def _curve(self) -> list[float]:
        key = self._bands
        if key != self._cache_key:
            self._cache_key = key
            self._cache = [peq.gain_at(key, hz) for hz in self._frequencies]
        return self._cache

    def _draw(self, _area, cr: cairo.Context, width: int, height: int) -> None:
        fg = self.get_color()
        style = Adw.StyleManager.get_default()
        accent = style.get_accent_color_rgba() if self._editable else fg
        strength = 1.0 if self._editable else 0.45
        x0, y0, w, h = self._plot()

        def ink(color, alpha: float) -> None:
            cr.set_source_rgba(color.red, color.green, color.blue, alpha)

        # Raster
        cr.set_line_width(1.0)
        if self._interactive:
            cr.select_font_face("sans-serif", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
            cr.set_font_size(10.5)
            for hz in GRID_FREQUENCIES:
                x = round(self._x(hz)) + 0.5
                ink(fg, 0.10)
                cr.move_to(x, y0)
                cr.line_to(x, y0 + h)
                cr.stroke()
                text = fmt.frequency_short(hz)
                extents = cr.text_extents(text)
                ink(fg, 0.55)
                cr.move_to(min(max(x - extents.width / 2, x0), x0 + w - extents.width), y0 + h + 16)
                cr.show_text(text)
            for db in (-12, -6, 0, 6, 12):
                y = round(self._y(db)) + 0.5
                ink(fg, 0.22 if db == 0 else 0.10)
                cr.move_to(x0, y)
                cr.line_to(x0 + w, y)
                cr.stroke()
                text = ("%+d" % db).replace("-", "−") if db else "0 dB"
                extents = cr.text_extents(text)
                ink(fg, 0.55)
                cr.move_to(x0 - extents.width - 7, y + 3.5)
                cr.show_text(text)
        else:
            ink(fg, 0.2)
            y = round(self._y(0)) + 0.5
            cr.move_to(x0, y)
            cr.line_to(x0 + w, y)
            cr.stroke()

        if not self._bands:
            return
        curve = self._curve()
        xs = [self._x(hz) for hz in self._frequencies]

        cr.save()
        cr.rectangle(x0, y0, w, h)
        cr.clip()

        # Fläche zwischen Kurve und Nulllinie
        zero = self._y(0)
        cr.move_to(xs[0], zero)
        for x, db in zip(xs, curve):
            cr.line_to(x, self._y(db))
        cr.line_to(xs[-1], zero)
        cr.close_path()
        ink(accent, 0.16 * strength)
        cr.fill()

        # Was mit Preamp am Ende wirklich anliegt
        if self._interactive and abs(self._preamp) >= 0.05:
            cr.set_dash([4.0, 4.0])
            cr.set_line_width(1.2)
            ink(fg, 0.45)
            for i, (x, db) in enumerate(zip(xs, curve)):
                (cr.move_to if i == 0 else cr.line_to)(x, self._y(db + self._preamp))
            cr.stroke()
            cr.set_dash([])

        # Anteil des ausgewählten Bandes
        if self._interactive and 0 <= self._selected < len(self._bands) and self._bands[self._selected].gain != 0:
            band = self._bands[self._selected]
            cr.set_line_width(1.2)
            ink(accent, 0.55 * strength)
            for i, hz in enumerate(self._frequencies):
                (cr.move_to if i == 0 else cr.line_to)(xs[i], self._y(peq.band_gain_at(band, hz)))
            cr.stroke()

        cr.set_line_width(2.4 if self._interactive else 1.8)
        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        ink(accent, strength)
        for i, (x, db) in enumerate(zip(xs, curve)):
            (cr.move_to if i == 0 else cr.line_to)(x, self._y(db))
        cr.stroke()
        cr.restore()

        if not self._interactive:
            return

        # Punkte; der ausgewählte zuletzt, damit er oben liegt.
        dark = style.get_dark()
        order = [i for i in range(len(self._bands)) if i != self._selected] + ([self._selected] if self._selected < len(self._bands) else [])
        cr.select_font_face("sans-serif", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        cr.set_font_size(10.5)
        for index in order:
            band = self._bands[index]
            cx, cy = self._x(band.freq), self._y(band.gain)
            selected = index == self._selected
            cr.new_path()  # sonst zieht arc() eine Linie vom Ende der letzten Beschriftung herüber
            cr.arc(cx, cy, HANDLE_RADIUS, 0, 2 * math.pi)
            if selected:
                ink(accent, strength)
                cr.fill()
            else:
                cr.set_source_rgba(*((0.16, 0.16, 0.18) if dark else (1, 1, 1)), 0.96)
                cr.fill_preserve()
                cr.set_line_width(1.6)
                ink(accent, 0.9 * strength)
                cr.stroke()
            text = str(index + 1)
            extents = cr.text_extents(text)
            if selected:
                cr.set_source_rgba(1, 1, 1, 1)
            else:
                ink(fg, 0.85)
            cr.move_to(cx - extents.width / 2 - extents.x_bearing, cy - extents.height / 2 - extents.y_bearing)
            cr.show_text(text)
