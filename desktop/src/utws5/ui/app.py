"""Programmstart: Anwendung, Aktionen, Tray-Symbol und Hintergrundbetrieb."""
from __future__ import annotations

import faulthandler
import os
import signal
import sys
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from .. import APP_ID, APP_NAME, VERSION, gaia, i18n, store  # noqa: E402

# Die Sprache muss feststehen, bevor die Oberfläche geladen wird: Viele Texte entstehen beim Aufbau.
i18n.setup_from_settings(store.config_dir() / "settings.json")

from ..avahi import AvahiDiscovery  # noqa: E402
from ..bluez import Bluez  # noqa: E402
from ..i18n import _  # noqa: E402
from ..keepalive import KeepAlive  # noqa: E402
from ..model import AppModel, preset_name  # noqa: E402
from ..tray import MenuItem, Tray  # noqa: E402
from . import dialogs, fmt  # noqa: E402
from .widgets import on_main_thread  # noqa: E402
from .window import PAGE_NAMES, Window  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "data"
# Beim Start aus dem Quellbaum liegen die Theme-Icons neben dem Paket.
SOURCE_ICONS = Path(__file__).resolve().parents[3] / "data" / "icons"

SKIP_INTRO = "UTWS5_SKIP_INTRO"


class Application(Adw.Application):
    SHUTDOWN_LIMIT_S = 8

    def __init__(self, transport_for=None, discovery=None, intro: bool = False) -> None:
        """`transport_for` ersetzt in Prüfläufen die Bluetooth-Verbindung durch ein simuliertes Gerät.

        Dann werden auch BlueZ, der Dauer-Stream und Avahi nicht angefasst – ein Prüflauf darf am
        Rechner nichts verändern. `discovery` kann dafür eine eigene Geräteerkennung mitgeben.
        `intro`: Startanimation beim ersten Öffnen des Fensters zeigen.
        """
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        self._transport_for = transport_for
        self._discovery = discovery
        GLib.set_application_name(APP_NAME)
        self.add_main_option("background", ord("b"), GLib.OptionFlags.NONE, GLib.OptionArg.NONE,
                             _("Ohne Fenster im Hintergrund starten (für den Start beim Anmelden)"), None)
        self.add_main_option("version", ord("v"), GLib.OptionFlags.NONE, GLib.OptionArg.NONE, _("Version ausgeben"), None)
        self.model: AppModel | None = None
        self.window: Window | None = None
        self.tray: Tray | None = None
        self._intro = intro
        self._background_notified = False
        self.restart_requested = False

    def do_handle_local_options(self, options: GLib.VariantDict) -> int:
        if options.contains("version"):
            print(f"{APP_NAME} {VERSION}")
            return 0
        return -1

    # ---------------------------------------------------------------------- Start

    def do_startup(self) -> None:
        if not Gtk.init_check():
            sys.exit(APP_NAME + ": " + _("keine grafische Sitzung gefunden."))
        Adw.Application.do_startup(self)
        display = Gdk.Display.get_default()
        provider = Gtk.CssProvider()
        provider.load_from_path(str(DATA / "style.css"))
        Gtk.StyleContext.add_provider_for_display(display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        theme = Gtk.IconTheme.get_for_display(display)
        theme.add_search_path(str(DATA / "icons"))
        if SOURCE_ICONS.is_dir():
            theme.add_search_path(str(SOURCE_ICONS))
        Gtk.Window.set_default_icon_name(APP_ID)
        # Die Leserichtung folgt der Sprache der Texte, nicht der Region des Systems.
        Gtk.Widget.set_default_direction(Gtk.TextDirection.RTL if i18n.active in i18n.RIGHT_TO_LEFT else Gtk.TextDirection.LTR)

        if self._transport_for is None:
            bluez = Bluez(on_change=lambda: self.model.on_bluetooth_changed() if self.model else None)
            self.model = AppModel(store.config_dir(), store.cache_dir(), dispatch=on_main_thread, bluez=bluez, keep_alive=KeepAlive(),
                                  discovery=AvahiDiscovery())
        else:
            self.model = AppModel(store.config_dir(), store.cache_dir(), dispatch=on_main_thread,
                                  transport_for=self._transport_for, discovery=self._discovery)

        self._add_action("quit", self.quit, ["<Control>q"])
        self._add_action("about", lambda: dialogs.about_dialog().present(self.props.active_window))
        self._add_action("shortcuts", lambda: dialogs.shortcuts_dialog().present(self.props.active_window), ["<Control>question"])
        self._add_action("open", self.activate)
        for index, name in enumerate(PAGE_NAMES):
            self.set_accels_for_action(f"win.show-page::{name}", [f"<Control>{index + 1}"])
        for action, accel in (("win.refresh", "<Control>r"), ("win.new-profile", "<Control>n"), ("win.import-autoeq", "<Control>f"),
                              ("win.import-file", "<Control>o"), ("win.import-clipboard", "<Control><Shift>v"),
                              ("win.export-all", "<Control>s"), ("win.toggle-eq", "<Control>e")):
            self.set_accels_for_action(action, [accel])

        connection = self.get_dbus_connection()
        if connection is not None:
            self.tray = Tray(connection, APP_ID, APP_NAME, f"{APP_ID}-symbolic",
                             icon_theme_path=str(SOURCE_ICONS) if SOURCE_ICONS.is_dir() else "", on_activate=self.activate)
            self.tray.start()
        self.model.subscribe(self._update_tray)
        self._update_tray()

        # Abmelden oder `kill` soll sauber trennen und speichern, nicht mitten im Schreiben abbrechen.
        for number in (signal.SIGTERM, signal.SIGINT):
            GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, number, lambda: self.quit() or False)

        # Die Anwendung lebt, bis ausdrücklich beendet wird; ob das Schließen des Fensters
        # beendet, entscheidet window_closing().
        self.hold()
        self.model.start()

    def _add_action(self, name: str, handler, accels: list[str] | None = None) -> None:
        action = Gio.SimpleAction.new(name, None)
        action.connect("activate", lambda *_: handler())
        self.add_action(action)
        if accels:
            self.set_accels_for_action(f"app.{name}", accels)

    def do_command_line(self, command_line: Gio.ApplicationCommandLine) -> int:
        options = command_line.get_options_dict()
        if options.contains("background") and self.window is None:
            # Start beim Anmelden: kein Fenster, nur Verbindung und Tray-Symbol. Wird es später geöffnet,
            # läuft die App schon – dann ohne Startanimation.
            self._intro = False
            return 0
        self.activate()
        return 0

    def do_activate(self) -> None:
        if self.window is None:
            self.window = Window(self, self.model, intro=self._intro)
        self.window.present()

    # ---------------------------------------------------------------- Hintergrund

    def window_closing(self, window: Window) -> bool:
        """Liefert True, wenn das Fenster nur versteckt wird."""
        if self.model.settings.keep_running_on_close:
            window.set_visible(False)
            if not (self.tray and self.tray.visible) and not self._background_notified:
                # Ohne Tray-Symbol wäre sonst nicht zu sehen, dass die App noch läuft.
                self._background_notified = True
                note = Gio.Notification.new(_("{app} läuft im Hintergrund weiter").format(app=APP_NAME))
                note.set_body(_("Die Verbindung zum UTWS5 bleibt bestehen. Zum Öffnen die App erneut starten."))
                note.add_button(_("Beenden"), "app.quit")
                note.set_default_action("app.open")
                self.send_notification("background", note)
            return True
        self.quit()
        return False

    def restart(self) -> None:
        """Beendet sauber und startet danach neu (für den Sprachwechsel)."""
        self.restart_requested = True
        self.quit()

    def do_shutdown(self) -> None:
        # Notausstieg: Hängt beim Abbauen etwas, endet der Prozess trotzdem (samt Spur auf stderr).
        try:
            faulthandler.dump_traceback_later(self.SHUTDOWN_LIMIT_S, exit=True)
        except (AttributeError, OSError, ValueError, RuntimeError):
            pass  # kein brauchbares stderr
        if self.tray is not None:
            self.tray.stop()
        if self.model is not None:
            self.model.shutdown()
        self.withdraw_notification("background")
        Adw.Application.do_shutdown(self)

    # ------------------------------------------------------------------------- Tray

    def _update_tray(self) -> None:
        if self.tray is None:
            return
        model = self.model
        state = model.device
        connected = state.is_connected
        controller = model.controller

        if connected:
            status = f"{model.device_name} · L {fmt.percent(state.battery_left)} · R {fmt.percent(state.battery_right)}"
            if state.active_codec:
                status += " · " + fmt.codec(state.active_codec)
        else:
            status = model.status_text
        items = [
            MenuItem(_("{app} öffnen").format(app=APP_NAME), self.activate),
            MenuItem(separator=True),
        ]
        if connected:
            # Reine Anzeigezeilen: Gerät, Akku beider Seiten, gerade ausgehandelter Codec.
            items.append(MenuItem(model.device_name, None))
            items.append(MenuItem(_("Akku: L {left} · R {right}").format(
                left=fmt.percent(state.battery_left), right=fmt.percent(state.battery_right)), None))
            items.append(MenuItem(_("Codec: {name}").format(name=fmt.codec(state.active_codec)), None))
            items.append(MenuItem(separator=True))
        else:
            items.append(MenuItem(status, None))
        ambient_on = connected and bool(state.ambient_level)
        ambient_label = _("Ambient · Stufe {level}").format(level=state.ambient_level) if ambient_on else _("Ambient")
        items.append(MenuItem(ambient_label, lambda: controller.set_ambient_enabled(not ambient_on), enabled=connected, checked=ambient_on))
        eq_on = connected and bool(state.eq_enabled)
        items.append(MenuItem(_("Equalizer"), lambda: controller.set_eq_enabled(not eq_on), enabled=connected and state.eq_enabled is not None, checked=eq_on))

        # Presets im Verstärker: die sieben festen und die beiden Slots. Bei ausgeschaltetem EQ bleibt alles, wie es ist.
        if connected and state.eq_preset is not None:
            items.append(MenuItem(separator=True))
            for preset in range(gaia.NAME_STORE_PRESET):
                slot = preset - gaia.FIRST_USER_PRESET
                label = preset_name(preset) if slot < 0 else model.slot_title(slot)
                active = state.eq_preset == preset
                items.append(MenuItem(label, lambda preset=preset: model.select_preset(preset),
                                      enabled=active or not model.eq_locked, checked=active))
        items.append(MenuItem(separator=True))
        if connected or model.is_busy_connecting:
            items.append(MenuItem(_("Trennen"), model.disconnect))
        else:
            items.append(MenuItem(_("Verbinden"), model.connect, enabled=model.has_device))
        items.append(MenuItem(_("Beenden"), self.quit))
        self.tray.set_menu(items)
        self.tray.set_title(f"{APP_NAME} – {status}" if connected else APP_NAME)


def main() -> int:
    # Nach dem Neustart wegen eines Sprachwechsels nicht noch einmal.
    application = Application(intro=os.environ.pop(SKIP_INTRO, None) is None)
    status = application.run(sys.argv)
    faulthandler.cancel_dump_traceback_later()
    if application.restart_requested:
        # Derselbe Aufruf noch einmal; die neue Sprache wird beim Start aus den Einstellungen gelesen.
        arguments = [a for a in sys.orig_argv[1:] if a not in ("--background", "-b")]
        os.environ[SKIP_INTRO] = "1"
        os.execv(sys.executable, [sys.executable, *arguments])
    return status
