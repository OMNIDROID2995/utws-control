"""Übersicht: Produktfoto mit Akkustand, daneben die wichtigsten Schalter."""
from __future__ import annotations

from pathlib import Path

from gi.repository import Adw, Gdk, GLib, Gtk

from .. import gaia
from ..bitrate import BitrateMeter, adapter_index
from ..i18n import _
from ..model import AppModel, preset_name
from . import fmt
from .widgets import Guard, ScaleRow, keep_left_to_right, set_switch, side_badge

DATA = Path(__file__).resolve().parent.parent / "data"


class BatteryTile(Gtk.Box):
    def __init__(self, side: str) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6, hexpand=True, css_classes=["battery"])
        self._side = _("Links") if side == "L" else _("Rechts")
        head = Gtk.Box(spacing=10)
        head.append(side_badge(side))
        self._value = Gtk.Label(xalign=0, hexpand=True, css_classes=["battery-value"])
        head.append(self._value)
        self._bar = Gtk.LevelBar(min_value=0, max_value=100)
        # Die eingebauten Schwellen färben sonst grün/gelb; hier zählt nur „fast leer“.
        for name in ("low", "high", "full"):
            self._bar.remove_offset_value(name)
        self.append(head)
        self.append(self._bar)

    def set_level(self, level: int | None) -> None:
        self._value.set_label(fmt.percent(level))
        self._bar.set_value(level or 0)
        if level is not None and level <= 15:
            self._bar.add_css_class("low")
        else:
            self._bar.remove_css_class("low")
        self.update_property([Gtk.AccessibleProperty.LABEL], [_("Akku {side}: {level}").format(side=self._side, level=fmt.percent(level))])


class HomePage(Adw.Bin):
    def __init__(self, model: AppModel, show_page, show_codec) -> None:
        super().__init__()
        self._model = model
        self._guard = Guard()

        # ------------------------------------------------------------ Bühne (links)
        stage = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, css_classes=["stage"], hexpand=True, valign=Gtk.Align.START)
        self._name = Gtk.Label(xalign=0, css_classes=["stage-title"], ellipsize=3)
        self._status = Gtk.Label(xalign=0, css_classes=["stage-status"], wrap=True)
        picture = Gtk.Picture(content_fit=Gtk.ContentFit.CONTAIN, can_shrink=True, height_request=220, vexpand=True)
        picture.set_paintable(Gdk.Texture.new_from_filename(str(DATA / "amplifier.png")))
        picture.set_alternative_text(_("FiiO UTWS5 in der Ladeschale"))
        batteries = Gtk.Box(spacing=12, homogeneous=True)
        self._left = BatteryTile("L")
        self._right = BatteryTile("R")
        batteries.append(self._left)
        batteries.append(self._right)
        keep_left_to_right(batteries)  # links bleibt links, wie auf dem Bild darüber
        stage.append(self._name)
        stage.append(self._status)
        self._codec = Gtk.Button(css_classes=["flat", "codec-chip"], halign=Gtk.Align.START)
        self._codec.connect("clicked", lambda _b: show_codec())
        stage.append(picture)
        stage.append(batteries)
        stage.append(self._codec)

        # ------------------------------------------------------- Schalter (rechts)
        controls = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=24, hexpand=True, valign=Gtk.Align.START)

        quick = Adw.PreferencesGroup(title=_("Schnellzugriff"))
        self._ambient = Adw.SwitchRow(title=_("Ambient-Modus"), icon_name="fiio-ambient-symbolic")
        self._ambient.connect("notify::active", lambda row, _: None if self._guard.active else model.controller.set_ambient_enabled(row.get_active()))
        self._eq = Adw.SwitchRow(title=_("Equalizer"), icon_name="fiio-equalizer-symbolic")
        self._eq.connect("notify::active", lambda row, _: None if self._guard.active else model.controller.set_eq_enabled(row.get_active()))
        quick.add(self._ambient)
        quick.add(self._eq)
        for row, page in ((self._ambient, "ambient"), (self._eq, "eq")):
            button = Gtk.Button(icon_name="go-next-symbolic", valign=Gtk.Align.CENTER, css_classes=["flat"], tooltip_text=_("Einstellungen öffnen"))
            button.connect("clicked", lambda _b, page=page: show_page(page))
            row.add_suffix(button)

        self._codec_row = Adw.ActionRow(title=_("Codec dieses Rechners ändern"), icon_name="audio-card-symbolic", activatable=True)
        self._codec_row.add_suffix(Gtk.Image(icon_name="go-next-symbolic"))
        self._codec_row.connect("activated", lambda _row: show_codec())
        quick.add(self._codec_row)

        volume = Adw.PreferencesGroup(title=_("Lautstärke"))
        self._media = ScaleRow(_("Medienlautstärke"), 0, gaia.VOLUME_MAX, model.controller.set_media_volume)
        volume.add(self._media)

        controls.append(quick)
        controls.append(volume)

        self._columns = Gtk.Box(spacing=28, margin_top=24, margin_bottom=24, margin_start=18, margin_end=18)
        self._columns.append(stage)
        self._columns.append(controls)
        clamp = Adw.Clamp(maximum_size=1080, tightening_threshold=800, child=self._columns)
        self.set_child(Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, child=clamp))

        # Die Bitrate wird nur gemessen, solange die Übersicht zu sehen ist.
        self._meter = BitrateMeter()
        self._bitrate: int | None = None
        self._bitrate_timer = 0
        self._codec.set_tooltip_text(_("Die Bitrate ist gemessen: So viel Ton sendet dieser Rechner gerade über Bluetooth."))
        self.connect("map", lambda _w: self._measure(True))
        self.connect("unmap", lambda _w: self._measure(False))

        model.subscribe(self.refresh)
        self.refresh()

    BITRATE_INTERVAL_S = 2

    def _measure(self, on: bool) -> None:
        if self._bitrate_timer:
            GLib.source_remove(self._bitrate_timer)
            self._bitrate_timer = 0
        self._meter.reset()
        self._bitrate = None
        if on:
            self._sample()
            self._bitrate_timer = GLib.timeout_add_seconds(self.BITRATE_INTERVAL_S, self._sample)
        self._show_codec()

    def _sample(self) -> bool:
        model = self._model
        device = None
        if model.bluez is not None and model.device.is_connected:
            device = model.bluez.find(model.settings.device_address)
        self._bitrate = self._meter.sample(adapter_index(device.path) if device is not None and device.connected else None)
        self._show_codec()
        return GLib.SOURCE_CONTINUE

    def _show_codec(self) -> None:
        state = self._model.device
        known = state.is_connected and state.active_codec is not None
        self._codec.set_visible(known)
        self._codec_row.set_subtitle(_("Gerade verwendet: {codec}").format(codec=fmt.codec(state.active_codec)) if known
                                     else _("Codec und Klangqualität wählen"))
        text = _("Codec: {name}").format(name=fmt.codec(state.active_codec))
        if self._bitrate is not None:
            text += " · " + _("{rate} kbit/s").format(rate=self._bitrate)
        self._codec.set_label(text)

    def set_narrow(self, narrow: bool) -> None:
        """Schmales Fenster: Foto über den Schaltern statt daneben."""
        self._columns.set_orientation(Gtk.Orientation.VERTICAL if narrow else Gtk.Orientation.HORIZONTAL)

    def refresh(self) -> None:
        model = self._model
        state = model.device
        settings = model.settings
        connected = state.is_connected

        self._name.set_label(model.device_name)
        self._status.set_label(model.status_text)
        self._show_codec()
        self._left.set_level(state.battery_left if connected else None)
        self._right.set_level(state.battery_right if connected else None)

        ambient = state.ambient_level
        set_switch(self._ambient, (ambient > 0) if connected and ambient is not None else None, self._guard)
        if not connected or ambient is None:
            self._ambient.set_subtitle("")
        elif ambient > 0:
            self._ambient.set_subtitle(_("Ein · Stufe {level}").format(level=ambient))
        else:
            self._ambient.set_subtitle(_("Aus · Stufe {level} beim Einschalten").format(level=settings.ambient_level))

        set_switch(self._eq, state.eq_enabled if connected else None, self._guard)
        preset = state.eq_preset if connected else None
        if preset is None or state.eq_enabled is None:
            self._eq.set_subtitle("")
        else:
            if preset < gaia.FIRST_USER_PRESET:
                name = preset_name(preset)
            elif preset < gaia.NAME_STORE_PRESET:
                name = model.slot_title(preset - gaia.FIRST_USER_PRESET)
            else:
                name = "UserEq3"
            self._eq.set_subtitle((_("Ein · {name}") if state.eq_enabled else _("Aus · {name}")).format(name=name))

        self._media.set_value(state.media_volume if connected else None)
