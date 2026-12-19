"""Startanimation „Klangwelle“: Eine blau-rote Welle rollt sich zu den beiden Ohrbügeln des Icons auf.

Läuft einmal, wenn die App wirklich neu startet. Die Oberfläche darunter ist schon fertig und die
Verbindung wird währenddessen aufgebaut; ein Klick oder eine Taste springt zum Ende. Zeiten und
Maße stimmen mit `StartAnimation.kt` der Android-App überein.
"""
from __future__ import annotations

import math

from gi.repository import Adw, Gdk, GLib, Graphene, Gsk, Gtk, Pango

from .. import APP_NAME

REVEAL_START, DURATION = 1.95, 2.55
WARM_UP = 0.1
MAX_STEP = 1 / 25  # stockt der Start kurz, läuft die Animation langsamer weiter, statt zu springen

BLUE, RED, GOLD = (0x2F, 0x8F, 0xF0), (0xD9, 0x25, 0x1B), (0xE9, 0xC4, 0x6A)
STAGE_TOP, STAGE_BOTTOM = (0x26, 0x24, 0x2A), (0x12, 0x11, 0x15)

# Das Motiv in den Koordinaten von artwork/icon.svg (1024 × 1024).
POINTS = 120
CENTER = (512.0, 516.0)
WAVE_Y = 560.0
SLIDERS = ((396.4, 310.4), (512.0, 262.8), (627.6, 324.0))  # Mitte und Knopf der drei Regler
SLIDER_Y, SLIDER_HALF = 290.0, 59.5


def seg(t: float, start: float, end: float) -> float:
    return max(0.0, min(1.0, (t - start) / (end - start)))


def out(x: float, power: int = 3) -> float:
    return 1 - (1 - x) ** power


def in_out(x: float) -> float:
    return 4 * x**3 if x < 0.5 else 1 - (2 - 2 * x) ** 3 / 2


def spring(x: float, frequency: float = 2.2, damping: float = 5.5) -> float:
    return 1 - math.exp(-damping * x) * math.cos(frequency * math.tau * x) if 0 < x < 1 else float(x >= 1)


def lerp(a: float, b: float, x: float) -> float:
    return a + (b - a) * x


def _icon(x: float, y: float) -> tuple[float, float]:
    return 277.4 + 1.7 * x, 412 + 1.7 * y


def _hook() -> list[tuple[float, float]]:
    """Der linke Bügel als gleichmäßig verteilte Punkte, vom Gehäuse bis zur Spitze."""
    raw = [(106.0, 146.0)]
    for c1, c2, end in (((128, 114), (133, 80), (122, 52)), ((111, 23), (90, 8), (67, 8)),
                        ((33, 8), (6, 32), (8, 63)), ((9, 79), (20, 89), (36, 94))):
        start = raw[-1]
        for i in range(1, 41):
            t, u = i / 40, 1 - i / 40
            raw.append(tuple(u**3 * a + 3 * u * u * t * b + 3 * u * t * t * c + t**3 * d for a, b, c, d in zip(start, c1, c2, end)))
    lengths = [0.0]
    for a, b in zip(raw, raw[1:]):
        lengths.append(lengths[-1] + math.dist(a, b))
    points, j = [], 0
    for i in range(POINTS):
        s = lengths[-1] * i / (POINTS - 1)
        while j < len(lengths) - 2 and lengths[j + 1] < s:
            j += 1
        f = (s - lengths[j]) / (lengths[j + 1] - lengths[j])
        points.append(_icon(lerp(raw[j][0], raw[j + 1][0], f), lerp(raw[j][1], raw[j + 1][1], f)))
    return points


HOOK = _hook()
TIP = _icon(36, 94)
BODY = (_icon(96, 156), _icon(44, 212))


def _rgba(color: tuple[int, int, int], alpha: float = 1.0) -> Gdk.RGBA:
    rgba = Gdk.RGBA()
    rgba.red, rgba.green, rgba.blue, rgba.alpha = color[0] / 255, color[1] / 255, color[2] / 255, max(0.0, min(1.0, alpha))
    return rgba


class _Stage(Gtk.Widget):
    """Zeichnet die Animation; am Ende öffnet sich ein Kreis auf die Oberfläche darunter."""

    def __init__(self) -> None:
        super().__init__(overflow=Gtk.Overflow.HIDDEN, accessible_role=Gtk.AccessibleRole.PRESENTATION)
        self.time = 0.0

    @property
    def reveal(self) -> float:
        return seg(self.time, REVEAL_START, DURATION)

    def do_snapshot(self, snapshot: Gtk.Snapshot) -> None:
        width, height = self.get_width(), self.get_height()
        if width <= 0 or height <= 0:
            return
        t, reveal = self.time, self.reveal
        cx, cy = width / 2, height * 0.45
        bounds = Graphene.Rect().init(0, 0, width, height)
        if reveal > 0:
            radius = math.hypot(cx, max(cy, height - cy)) * in_out(reveal)
            circle = Gsk.RoundedRect()
            circle.init_from_rect(Graphene.Rect().init(cx - radius, cy - radius, 2 * radius, 2 * radius), radius)
            snapshot.push_mask(Gsk.MaskMode.INVERTED_ALPHA)
            snapshot.push_rounded_clip(circle)
            snapshot.append_color(_rgba((0, 0, 0)), bounds)
            snapshot.pop()
            snapshot.pop()

        stops = [Gsk.ColorStop(), Gsk.ColorStop()]
        stops[0].offset, stops[0].color = 0.0, _rgba(STAGE_TOP)
        stops[1].offset, stops[1].color = 1.0, _rgba(STAGE_BOTTOM)
        snapshot.append_linear_gradient(bounds, Graphene.Point().init(0, 0), Graphene.Point().init(0, height), stops)

        size = min(width * 0.74, height * 0.6, 520)
        scale = size / 620
        snapshot.save()
        snapshot.translate(Graphene.Point().init(cx, cy))
        zoom = scale * lerp(1, 1.12, reveal**3)
        snapshot.scale(zoom, zoom)
        snapshot.translate(Graphene.Point().init(-CENTER[0], -CENTER[1]))
        self._draw_motif(snapshot, t, width / scale / 2 + 60)
        snapshot.restore()
        self._draw_name(snapshot, t, cx, cy + scale * 300, size / 470, 1 - reveal)
        if reveal > 0:
            snapshot.pop()

    # ------------------------------------------------------------------------ Teile

    @staticmethod
    def _line(snapshot: Gtk.Snapshot, points, width: float, color, alpha: float = 1.0, glow: float = 0.0) -> None:
        builder = Gsk.PathBuilder()
        builder.move_to(*points[0])
        for point in points[1:]:
            builder.line_to(*point)
        path = builder.to_path()
        passes = [(width + k * 13, glow * 0.05) for k in range(6, 0, -1)] if glow > 0.01 else []
        for line_width, opacity in (*passes, (width, alpha)):
            stroke = Gsk.Stroke.new(line_width)
            stroke.set_line_cap(Gsk.LineCap.ROUND)
            stroke.set_line_join(Gsk.LineJoin.ROUND)
            snapshot.append_stroke(path, stroke, _rgba(color, opacity))

    @staticmethod
    def _dot(snapshot: Gtk.Snapshot, x: float, y: float, radius: float, color, alpha: float = 1.0) -> None:
        if radius <= 0 or alpha <= 0:
            return
        builder = Gsk.PathBuilder()
        builder.add_circle(Graphene.Point().init(x, y), radius)
        snapshot.append_fill(builder.to_path(), Gsk.FillRule.WINDING, _rgba(color, alpha))

    def _draw_motif(self, snapshot: Gtk.Snapshot, t: float, span: float) -> None:
        morph = in_out(seg(t, 0.85, 1.5))
        amplitude = 135 * math.sin(math.pi * min(1.0, t / 1.5)) ** 0.8 if 0 < t < 1.5 else 0.0
        count = max(2, round(POINTS * out(seg(t, 0, 0.6))))
        left = []
        for i in range(count):
            f = i / (POINTS - 1)
            wave_x = 512 - span * f
            wave_y = WAVE_Y + amplitude * math.exp(-(f * 1.9) ** 2) * math.sin(t * 13 - f * 17)
            part = in_out(max(0.0, min(1.0, morph * 1.35 - 0.35 * (1 - f))))
            left.append((lerp(wave_x, HOOK[i][0], part), lerp(wave_y, HOOK[i][1], part)))
        line_width, glow = lerp(9, 27.2, morph), 1 - seg(t, 1.2, 1.8)
        body, tip = spring(seg(t, 1.25, 1.85), 1.5), spring(seg(t, 1.35, 1.9))
        for color, side in ((BLUE, lambda x: x), (RED, lambda x: 1024 - x)):
            self._line(snapshot, [(side(x), y) for x, y in left], line_width, color, glow=glow)
            if body > 0:
                end = (lerp(BODY[0][0], BODY[1][0], body), lerp(BODY[0][1], BODY[1][1], body))
                self._line(snapshot, [(side(BODY[0][0]), BODY[0][1]), (side(end[0] - 0.01), end[1])], 81.6 * min(1.0, body * 2.5), color)
            self._dot(snapshot, side(TIP[0]), TIP[1], 23 * tip, color)
        if morph < 1:
            y = WAVE_Y + (1 - morph) * amplitude * math.sin(t * 13)
            radius = 14 * (1 - morph) * out(seg(t, 0, 0.2))
            for k in range(5, 0, -1):
                self._dot(snapshot, 512, y, radius * (1 + k * 0.6), (255, 255, 255), 0.09 * (1 - morph))
            self._dot(snapshot, 512, y, radius, (255, 255, 255), 1 - morph)
        for i, (x, knob) in enumerate(SLIDERS):
            start = 1.3 + i * 0.08
            if t <= start:
                continue
            half = SLIDER_HALF * out(seg(t, start, start + 0.3), 5)
            self._line(snapshot, [(x, SLIDER_Y - half), (x, SLIDER_Y + half)], 17, GOLD)
            k = seg(t, start, start + 0.6)
            self._dot(snapshot, x, lerp(SLIDER_Y, knob, spring(k, 1.6, 5)), 28.9 * min(1.0, 3 * k), GOLD)

    def _draw_name(self, snapshot: Gtk.Snapshot, t: float, cx: float, top: float, unit: float, fade: float) -> None:
        alpha = out(seg(t, 1.45, 1.85)) * fade
        if alpha <= 0:
            return
        layout = self.create_pango_layout(APP_NAME)
        font = Pango.FontDescription()
        font.set_absolute_size(30 * unit * Pango.SCALE)
        layout.set_font_description(font)
        attributes = Pango.AttrList()
        attributes.insert(Pango.attr_letter_spacing_new(round((1.5 + 10 * (1 - out(seg(t, 1.45, 1.95), 5))) * unit * Pango.SCALE)))
        layout.set_attributes(attributes)
        text_width, _height = layout.get_pixel_size()
        snapshot.save()
        snapshot.translate(Graphene.Point().init(cx - text_width / 2, top + 24 * unit))
        snapshot.append_layout(layout, _rgba((0xED, 0xE8, 0xF5), alpha))
        snapshot.restore()


class IntroOverlay(Gtk.Overlay):
    """Legt die Animation über den Fensterinhalt und nimmt sie danach wieder weg."""

    def __init__(self, child: Gtk.Widget) -> None:
        super().__init__(child=child)
        self._last: int | None = None
        self._stage: _Stage | None = None
        if not Adw.get_enable_animations(child):
            return  # im System abgeschaltet
        self._stage = _Stage()
        self.add_overlay(self._stage)
        click = Gtk.GestureClick()
        click.connect("pressed", lambda *_: self.skip())
        self._stage.add_controller(click)
        self._keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        self._keys.connect("key-pressed", lambda *_: self.skip() or False)
        self.add_controller(self._keys)
        self._stage.add_tick_callback(self._tick)

    @property
    def running(self) -> bool:
        return self._stage is not None

    def skip(self) -> None:
        """Springt zum Öffnen der Oberfläche."""
        if self._stage is not None:
            self._stage.time = max(self._stage.time, REVEAL_START)

    def _tick(self, stage: _Stage, clock: Gdk.FrameClock) -> bool:
        now = clock.get_frame_time()
        if self._last is not None:
            stage.time += min((now - self._last) / 1_000_000, MAX_STEP)
        self._last = now
        if stage.time >= DURATION:
            # Nicht mitten im Bildaufbau umbauen.
            GLib.idle_add(self._finish)
            return GLib.SOURCE_REMOVE
        stage.queue_draw()
        self.queue_draw()
        return GLib.SOURCE_CONTINUE

    def _finish(self) -> bool:
        if self._stage is not None:
            self.remove_overlay(self._stage)
            self.remove_controller(self._keys)
            self._stage = None
        return GLib.SOURCE_REMOVE

    def do_snapshot(self, snapshot: Gtk.Snapshot) -> None:
        if self._stage is None:
            Gtk.Overlay.do_snapshot(self, snapshot)
            return
        # Solange die Bühne alles verdeckt, muss der Inhalt darunter nicht jedes Mal gezeichnet werden.
        # Ohne Zoom wie unter Android: GTK müsste dafür alle Schriften in jeder Größe neu aufbereiten.
        if self._stage.reveal > 0:
            self.snapshot_child(self.get_child(), snapshot)
        self.snapshot_child(self._stage, snapshot)
        if self._stage.time < WARM_UP:
            # Einmal unsichtbar mitzeichnen: Das erste Zeichnen (Schrift, Bilder) dauert spürbar und würde
            # sonst die Animation kurz vor dem Öffnen anhalten.
            snapshot.push_opacity(0.004)
            self.snapshot_child(self.get_child(), snapshot)
            snapshot.pop()
