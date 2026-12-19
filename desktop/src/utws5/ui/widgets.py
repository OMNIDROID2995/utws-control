"""Kleine Bausteine, die mehrere Seiten benutzen."""
from __future__ import annotations

from typing import Callable

from gi.repository import Adw, GLib, Gtk

from ..i18n import _


def on_main_thread(function: Callable[[], None]) -> None:
    """Zuhörer aus Hintergrund-Threads in den GTK-Hauptthread holen."""
    # Vor dem nächsten Neuzeichnen, damit Regler und Kurve beim Ziehen ohne Verzug folgen.
    GLib.idle_add(lambda: function() and False, priority=GLib.PRIORITY_HIGH_IDLE)


class ScaleRow(Adw.PreferencesRow):
    """Eine Listenzeile mit Titel, Wertanzeige und Schieberegler über die ganze Breite."""

    def __init__(
        self,
        title: str,
        lower: int,
        upper: int,
        on_change: Callable[[int], None],
        format_value: Callable[[int], str] = str,
        marks: tuple[int, ...] = (),
        page: int = 4,
        origin: bool = True,
    ) -> None:
        super().__init__(title=title, activatable=False)
        self._on_change = on_change
        self._format = format_value
        self._silent = False

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, margin_top=10, margin_bottom=4, margin_start=12, margin_end=12)
        head = Gtk.Box(spacing=12)
        label = Gtk.Label(label=title, xalign=0, hexpand=True, ellipsize=3)
        self._value = Gtk.Label(xalign=1, css_classes=["dim-label", "numeric"])
        head.append(label)
        head.append(self._value)
        self.scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, lower, upper, 1)
        self.scale.set_draw_value(False)
        self.scale.set_round_digits(0)
        self.scale.set_has_origin(origin)
        self.scale.get_adjustment().set_page_increment(page)
        for mark in marks:
            self.scale.add_mark(mark, Gtk.PositionType.BOTTOM, None)
        self.scale.update_property([Gtk.AccessibleProperty.LABEL], [title])
        self.scale.connect("value-changed", self._changed)
        box.append(head)
        box.append(self.scale)
        self.set_child(box)
        self._show(lower)

    def _show(self, value: int) -> None:
        self._value.set_label(self._format(value))

    def _changed(self, scale: Gtk.Scale) -> None:
        value = int(round(scale.get_value()))
        self._show(value)
        if not self._silent:
            self._on_change(value)

    def set_value(self, value: int | None) -> None:
        """Wert vom Gerät übernehmen, ohne ihn zurückzusenden. None = noch unbekannt."""
        self.scale.set_sensitive(value is not None)
        if value is None:
            self._value.set_label("–")
            return
        if int(round(self.scale.get_value())) != value:
            self._silent = True
            self.scale.set_value(value)
            self._silent = False
        self._show(value)


class Guard:
    """Unterdrückt Rückmeldungen, während die Oberfläche Werte aus dem Zustand übernimmt."""

    def __init__(self) -> None:
        self.active = False

    def __enter__(self) -> "Guard":
        self.active = True
        return self

    def __exit__(self, *_exc) -> None:
        self.active = False


def set_switch(row, active: bool | None, guard: Guard) -> None:
    """Adw.SwitchRow oder Gtk.Switch auf den Zustand setzen; None = unbekannt → ausgegraut."""
    row.set_sensitive(active is not None)
    with guard:
        if row.get_active() != bool(active):
            row.set_active(bool(active))


def side_badge(side: str, small: bool = False) -> Gtk.Label:
    """Rundes „L“ (blau) oder „R“ (rot)."""
    classes = ["side-badge", "left" if side == "L" else "right"] + (["small"] if small else [])
    label = Gtk.Label(label=side, css_classes=classes, valign=Gtk.Align.CENTER, halign=Gtk.Align.CENTER)
    label.update_property([Gtk.AccessibleProperty.LABEL], [_("Links") if side == "L" else _("Rechts")])
    return label


def keep_left_to_right(widget: Gtk.Widget) -> None:
    """Nimmt ein fertig aufgebautes Widget samt Inhalt von der Spiegelung bei Rechts-nach-links-Schrift aus."""
    widget.set_direction(Gtk.TextDirection.LTR)
    child = widget.get_first_child()
    while child is not None:
        keep_left_to_right(child)
        child = child.get_next_sibling()


def battery_icon(level: int | None) -> str:
    if level is None:
        return "battery-missing-symbolic"
    return f"battery-level-{min(100, max(0, int(level / 10 + 0.5) * 10))}-symbolic"
