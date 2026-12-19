#!/usr/bin/env python3
"""Startet die App mit simuliertem Gerät, spielt ein Szenario durch und speichert Bildschirmfotos.

Gedacht für einen unsichtbaren Compositor, damit nichts auf dem echten Bildschirm erscheint:

    tools/snapshot.sh <zielordner> [szenario] [sprache]

Einstellungen und Profile landen in einem Wegwerf-Ordner, nicht in ~/.config.
"""
import json
import os
import sys
import tempfile
from pathlib import Path

out = Path(sys.argv[1]).resolve()
scenario = sys.argv[2] if len(sys.argv) > 2 else "tour"
out.mkdir(parents=True, exist_ok=True)
sandbox = Path(tempfile.mkdtemp(prefix="utws-control-snap-"))
os.environ["XDG_CONFIG_HOME"] = str(sandbox / "config")
os.environ["XDG_CACHE_HOME"] = str(sandbox / "cache")
(sandbox / "config" / "utws-control").mkdir(parents=True)
language = sys.argv[3] if len(sys.argv) > 3 else "de"
(sandbox / "config" / "utws-control" / "settings.json").write_text(json.dumps(
    {"device_address": "00:11:22:33:44:55", "device_name": "FIIO UTWS5", "language": language}))

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Graphene, Gtk  # noqa: E402

from utws5.fake import FakeMemory, FakeUtws5  # noqa: E402
from utws5.ui.app import Application  # noqa: E402

AUTOEQ = """Preamp: -3.3 dB
Filter 1: ON LSC Fc 105 Hz Gain 3.3 dB Q 0.70
Filter 2: ON PK Fc 1788 Hz Gain -3.0 dB Q 0.66
Filter 3: ON PK Fc 820 Hz Gain 2.2 dB Q 1.20
Filter 4: ON PK Fc 183 Hz Gain -1.4 dB Q 0.98
Filter 5: ON PK Fc 4409 Hz Gain 2.4 dB Q 0.47
Filter 6: ON HSC Fc 10000 Hz Gain -4.5 dB Q 0.70
Filter 7: ON PK Fc 4129 Hz Gain 0.9 dB Q 3.28
Filter 8: ON PK Fc 2785 Hz Gain -0.8 dB Q 3.98
Filter 9: ON PK Fc 1939 Hz Gain 0.5 dB Q 3.63
Filter 10: ON PK Fc 1358 Hz Gain -0.4 dB Q 4.13
"""

SCALE = 2 if scenario == "readme" else 1  # Bilder für die README in doppelter Auflösung

memory = FakeMemory()
app = Application(transport_for=lambda config: FakeUtws5(memory))
problems = []


def _log(level, fields, _count, _data):
    # Nur Warnungen und Schlimmeres sammeln; Info/Debug (Vulkan-Lader usw.) ist Rauschen.
    if level & (GLib.LogLevelFlags.LEVEL_WARNING | GLib.LogLevelFlags.LEVEL_CRITICAL | GLib.LogLevelFlags.LEVEL_ERROR):
        problems.append(GLib.log_writer_format_fields(level, fields, False))
    return GLib.LogWriterOutput.HANDLED


GLib.log_set_writer_func(_log, None)


def shot(name: str) -> None:
    if not name:
        return  # Zwischenschritt ohne Bild
    window = app.window
    width, height = window.get_width(), window.get_height()
    snapshot = Gtk.Snapshot()
    snapshot.scale(SCALE, SCALE)
    Gtk.WidgetPaintable.new(window).snapshot(snapshot, width, height)
    node = snapshot.to_node()
    if node is None:
        print("LEER", name)
        return
    texture = window.get_renderer().render_texture(node, Graphene.Rect().init(0, 0, width * SCALE, height * SCALE))
    texture.save_to_png(str(out / f"{name}.png"))
    print("shot", name, f"{width}x{height}")


def dark(on: bool) -> None:
    Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK if on else Adw.ColorScheme.FORCE_LIGHT)


def resize(width: int, height: int) -> None:
    app.window.set_default_size(width, height)


def standard_window() -> None:
    """Fenster wie ab Werk unter GNOME, unabhängig von den Vorlieben dieses Rechners."""
    Gtk.Settings.get_default().set_property("gtk-decoration-layout", ":close")
    resize(1180, 780)


def model():
    return app.model


def import_blessing() -> None:
    model().import_text(AUTOEQ, "Moondrop Blessing 2", source="AutoEq · oratory1990")


def close_dialogs() -> None:
    dialog = app.window.get_visible_dialog()
    if dialog is not None:
        dialog.force_close()


def confirm_import() -> None:
    model().confirm_import("Moondrop Blessing 2")
    close_dialogs()


def search_autoeq() -> None:
    app.window.activate_action("win.import-autoeq")
    app.window.get_visible_dialog()._search.set_text("blessing 2")


def eq():
    return app.window._eq


def first_profile() -> str:
    return model().profiles[0].id


def scroll(fraction: float) -> None:
    """Die gerade sichtbare Seite auf einen Bruchteil ihrer Höhe rollen."""
    def find(widget):
        if isinstance(widget, Gtk.ScrolledWindow):
            return widget
        child = widget.get_first_child()
        while child is not None:
            found = find(child)
            if found is not None:
                return found
            child = child.get_next_sibling()
        return None

    scrolled = find(app.window._stack.get_visible_child())
    if scrolled is not None:
        adjustment = scrolled.get_vadjustment()
        adjustment.set_value((adjustment.get_upper() - adjustment.get_page_size()) * fraction)


def page(name: str, fraction: float = 0.0) -> None:
    app.window.show_page(name)
    GLib.timeout_add(250, lambda: (scroll(fraction), False)[1])


SCENARIOS = {
    "tour": [
        ("01-uebersicht", lambda: dark(False)),
        ("02-ambient", lambda: page("ambient")),
        ("03-eq-slot", lambda: page("eq")),
        ("04-import-vorschau", import_blessing),
        ("05-eq-profil", lambda: (confirm_import(), eq()._select(4))),
        ("06-eq-in-slot-geladen", lambda: model().load_profile_to_slot(first_profile(), 0), 2500),
        ("07-eq-festes-preset", lambda: model().select_preset(1)),
        ("08-eq-gesperrt", lambda: (model().select_preset(7), model().controller.set_eq_enabled(False))),
        ("09-audio", lambda: (model().controller.set_eq_enabled(True), page("audio"))),
        ("10-audio-filter", lambda: page("audio", 0.3)),
        ("11-audio-codecs", lambda: page("audio", 0.62)),
        ("12-audio-rechner", lambda: page("audio", 1.0)),
        ("13-geraet", lambda: page("device")),
        ("14-geraet-tasten", lambda: page("device", 0.45)),
        ("15-geraet-app", lambda: page("device", 1.0)),
        ("16-abgleich", lambda: (page("eq"), model().set_sync_enabled(True), app.window.activate_action("win.sync"))),
        ("17-protokoll", lambda: (close_dialogs(), model().set_sync_enabled(False), app.window.activate_action("win.show-log"))),
        ("18-tastenkuerzel", lambda: (close_dialogs(), app.activate_action("shortcuts"))),
        ("19-dunkel-eq", lambda: (close_dialogs(), dark(True), page("eq"))),
        ("20-dunkel-audio", lambda: page("audio", 0.3)),
        ("21-dunkel-uebersicht", lambda: page("home")),
        ("22-mittel-eq", lambda: (dark(False), resize(900, 760), page("eq"))),
        ("23-schmal-uebersicht", lambda: (resize(480, 820), page("home"))),
        ("24-schmal-audio", lambda: page("audio", 0.3)),
        ("25-schmal-geraet", lambda: page("device", 0.45)),
        ("26-getrennt", lambda: (resize(1240, 820), page("eq"), model().disconnect())),
    ],
    # Nur die Seiten, an denen sich Texte am meisten drängen – für die Durchsicht der Übersetzungen.
    "sprache": [
        ("01-uebersicht", lambda: dark(False)),
        ("02-eq", lambda: page("eq")),
        ("03-audio-filter", lambda: page("audio", 0.3)),
        ("04-geraet-tasten", lambda: page("device", 0.45)),
        ("05-codec-sprung", lambda: app.window.show_computer_codec(), 1500),
        ("06-schmal-audio", lambda: (resize(480, 820), page("audio", 0.3))),
    ],
    # Die Bilder in docs/screenshots/ (Sprache: en).
    "readme": [
        ("", standard_window, 1500),
        ("desktop-overview", lambda: dark(False)),
        ("", import_blessing),
        ("", lambda: (confirm_import(), model().setup_long_names())),
        ("", lambda: (page("eq"), model().load_profile_to_slot(first_profile(), 0)), 3000),
        ("desktop-equalizer", lambda: (app.window._toasts.dismiss_all(), eq()._select(1)), 1500),
        ("desktop-dac-filter", lambda: page("audio", 0.37), 1500),
        ("desktop-device", lambda: page("device"), 1200),
        ("desktop-equalizer-dark", lambda: (dark(True), page("eq")), 1500),
        ("desktop-overview-dark", lambda: page("home"), 1500),
    ],
    # Braucht Internet: lädt den öffentlichen AutoEq-Index.
    "autoeq": [
        ("30-autoeq-suche", lambda: (page("eq"), search_autoeq()), 6000),
    ],
}

steps = list(SCENARIOS[scenario])


def advance() -> bool:
    if not steps:
        for line in problems:
            print("GTK:", line.strip())
        app.quit()
        return False
    name, action, *rest = steps.pop(0)
    wait = rest[0] if rest else 900
    try:
        action()
    except Exception as error:  # das Szenario soll weiterlaufen und den Fehler zeigen
        import traceback
        traceback.print_exc()
        print("FEHLER in", name, error)
    GLib.timeout_add(wait, lambda: (shot(name), GLib.timeout_add(100, advance), False)[2])
    return False


def start() -> bool:
    if app.window is None or not app.model.device.is_connected:
        return True
    GLib.timeout_add(400, advance)
    return False


GLib.timeout_add(200, start)
GLib.timeout_add_seconds(90, lambda: (print("ZEITÜBERSCHREITUNG"), app.quit(), False)[2])
status = app.run([sys.argv[0]])
import shutil  # noqa: E402

shutil.rmtree(sandbox, ignore_errors=True)
sys.exit(status)
