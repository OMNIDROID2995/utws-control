#!/usr/bin/env python3
"""Bedient die echte Oberfläche mit simuliertem Gerät und prüft, was dabei am Gerät ankommt.

    tools/headless.sh tools/check_ui.py            (Quellbaum)
    UTWS_CONTROL_TREE=<entpacktes Paket>/usr/lib/python3.X/site-packages tools/headless.sh tools/check_ui.py

Einstellungen und Profile landen in einem Wegwerf-Ordner, nicht in ~/.config.
"""
import json
import os
import sys
import tempfile
from pathlib import Path

_sandbox = tempfile.TemporaryDirectory(prefix="utws-control-check-")
sandbox = Path(_sandbox.name)
os.environ["XDG_CONFIG_HOME"] = str(sandbox / "config")
os.environ["XDG_CACHE_HOME"] = str(sandbox / "cache")
(sandbox / "config" / "utws-control").mkdir(parents=True)
(sandbox / "config" / "utws-control" / "settings.json").write_text(json.dumps(
    {"device_address": "00:11:22:33:44:55", "device_name": "FIIO UTWS5", "language": "de"}))

tree = os.environ.get("UTWS_CONTROL_TREE") or str(Path(__file__).resolve().parent.parent / "src")
sys.path.insert(0, tree)
import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, GLib, Gtk  # noqa: E402

import utws5  # noqa: E402
from utws5 import autostart, gaia, peq  # noqa: E402
from utws5.fake import FakeMemory, FakeUtws5  # noqa: E402
from utws5.ui.app import Application  # noqa: E402
from utws5.ui.device import button_rows  # noqa: E402

print("Paket geladen aus:", Path(utws5.__file__).parent)
BLESSING = "Preamp: -3.3 dB\n" + "\n".join(
    f"Filter {i + 1}: ON PK Fc {f} Hz Gain {g} dB Q 1.00"
    for i, (f, g) in enumerate([(105, 3.3), (1788, -3.0), (820, 2.2), (183, -1.4), (4409, 2.4), (10000, -4.5), (4129, 0.9), (2785, -0.8), (1939, 0.5), (1358, -0.4)]))

# Das simulierte Gerät ersetzt die Bluetooth-Verbindung; BlueZ, Avahi und der Dauer-Stream bleiben dabei aus.
memory = FakeMemory()
# Beide Slots enthalten etwas Eigenes – nur dann gibt es Sicherungshinweis und Rückfrage vor dem Überschreiben.
for _slot, _gain in ((0, 25), (1, -15)):
    memory.bands[_slot][3] = (_gain, *memory.bands[_slot][3][1:])
UNTOUCHED = [list(memory.bands[1]), list(memory.bands[2])]
app = Application(transport_for=lambda config: FakeUtws5(memory))
failures = []
warnings = []


def _log(level, fields, _count, _data):
    if level & (GLib.LogLevelFlags.LEVEL_WARNING | GLib.LogLevelFlags.LEVEL_CRITICAL | GLib.LogLevelFlags.LEVEL_ERROR):
        text = GLib.log_writer_format_fields(level, fields, False)
        # Im isolierten Test-Bus gibt es weder Barrierefreiheits- noch Benachrichtigungsdienst.
        if "atspi" not in text and "org.freedesktop.Notifications" not in text:
            warnings.append(text.strip())
    return GLib.LogWriterOutput.HANDLED


GLib.log_set_writer_func(_log, None)


def check(condition, text: str) -> None:
    print(("  ok     " if condition else "  FEHLER ") + text)
    if not condition:
        failures.append(text)


class FakeDrag:
    """Steht für die Zieh-Geste: Startpunkt, Umschalt-Taste, und merkt sich, ob sie angenommen wurde."""

    def __init__(self, x, y, shift=False):
        self.start, self.shift, self.state = (x, y), shift, None

    def set_state(self, state):
        self.state = state

    def get_start_point(self):
        return True, *self.start

    def get_current_event_state(self):
        return Gdk.ModifierType.SHIFT_MASK if self.shift else Gdk.ModifierType(0)


EQ_WRITES = (0xCC18, 0xCC2B, 0xCC1A, 0xCC30)
WRITES = {gaia.SET_DAC_FILTER, gaia.SET_BALANCE, gaia.SET_MEDIA_VOLUME, gaia.SET_TONE_VOLUME, gaia.SET_CALL_VOLUME, gaia.SET_IDLE_OFF,
          gaia.SET_EQ_ENABLED, gaia.SET_EQ_BAND, gaia.SET_EQ_PRESET, gaia.SET_PROMPT_LANGUAGE, gaia.SET_LEDS, gaia.SET_AMBIENT,
          gaia.SET_CODECS, gaia.SET_EQ_MASTER_GAIN, gaia.SET_EQ_PRESET_NAME, gaia.SHUTDOWN, gaia.RESET_PAIRING}
LOCKED = "Equalizer ist aus – der Verstärker bleibt unverändert."
toasts = []


def model():
    return app.model


def sent(command):
    return memory.sent(command)


def eq_writes():
    return tuple(sent(command) for command in EQ_WRITES)


def page(name):
    return app.window._stack.get_child_by_name(name)


def eq():
    return page("eq")


def dialog():
    return app.window.get_visible_dialog()


def descendants(widget):
    child = widget.get_first_child()
    while child is not None:
        yield child
        yield from descendants(child)
        child = child.get_next_sibling()


def button(parent, label):
    return next((w for w in descendants(parent) if isinstance(w, Gtk.Button) and w.get_label() == label), None)


def press(parent, label) -> bool:
    """Drückt den Knopf mit dieser Beschriftung – nur wenn es ihn gibt und er bedienbar ist."""
    target = button(parent, label)
    if target is None or not target.is_sensitive():
        return False
    target.emit("clicked")
    return True


def labels(widget):
    return [w.get_label() for w in descendants(widget) if isinstance(w, Gtk.Label)]


def click_row(listbox, match):
    row = next(r for r in descendants(listbox) if isinstance(r, Gtk.ListBoxRow) and match(r))
    listbox.emit("row-activated", row)


def settle():
    """Ausstehende Aktualisierungen der Oberfläche abarbeiten (wie zwischen zwei echten Mausereignissen)."""
    context = GLib.MainContext.default()
    while context.iteration(False):
        pass


def drag(index, to_hz, to_db, shift=False):
    settle()
    graph = eq().graph
    band = model().editor.profile.bands[index]
    x, y = graph._x(band.freq), graph._y(band.gain)
    gesture = FakeDrag(x, y, shift)
    graph._drag_begin(gesture, x, y)
    graph._drag_update(gesture, graph._x(to_hz) - x, graph._y(to_db) - y)
    graph._drag_end()
    return gesture.state


def raw(profile):
    """Die Kurve eines Profils so, wie sie im Gerät stehen muss."""
    return [peq.decode_raw_band(peq.encode_band(0, index, band)) for index, band in enumerate(profile.bands)]


# ------------------------------------------------------------------------- Schritte

memo = {}


def step_start():
    state = model().device
    check(state.is_connected and state.name == "FIIO UTWS5", "simuliertes Gerät verbunden und ausgelesen")
    check(memory.received[0].command == 0x0005 and memory.received[1].command == 0xCC05, "nach dem Handshake kommt zuerst die Bereitschaftsprüfung (cc05)")
    written = [frame for frame in memory.received if frame.vendor == gaia.VENDOR_FIIO and frame.command & 0xFF in WRITES]
    check(not written, "beim Start wird nichts ins Gerät geschrieben")
    check(model().profiles == (), "die Bibliothek ist leer – der EQ des Geräts wird nicht ungefragt kopiert")
    app.window.show_page("eq")
    settle()
    editor = model().editor
    check((editor.kind, editor.slot, editor.title) == ("slot", 1, "UserEq2"), "der Equalizer zeigt den aktiven Slot (UserEq2)")
    check(eq()._unsaved_notice.get_visible(), "Hinweis: dieser EQ steht bisher nur im Gerät")
    rows = [r for r in descendants(eq()._device_list) if isinstance(r, Gtk.ListBoxRow)]
    check([r.preset for r in rows] == list(range(9)), "Liste im Gerät: sieben feste Presets und zwei Slots – UserEq3 fehlt")


def step_import():
    model().import_text(BLESSING, "Blessing 2")
    check(dialog() is not None, "Import zeigt erst eine Vorschau")
    check(len(model().profiles) == 0, "vor dem Bestätigen ist nichts gespeichert")
    model().confirm_import("Blessing 2")
    dialog().force_close()


def step_after_import():
    profile = model().profiles[0]
    editor = model().editor
    check(profile.name == "Blessing 2" and (editor.kind, editor.title) == ("profile", "Blessing 2"), "importiertes Profil liegt in der Bibliothek und wird gezeigt")
    check(eq_writes() == (0, 0, 0, 0), "der Import schreibt nichts ins Gerät")
    check(eq()._load.get_visible(), "Knopf „In den Verstärker laden“ ist da")
    memo["profile"] = profile.id
    app.window.activate_action("win.profile-load-0", GLib.Variant("s", profile.id))
    settle()
    check(isinstance(dialog(), Adw.AlertDialog), "Laden in einen ungesicherten Slot fragt vorher nach")
    check(eq_writes() == (0, 0, 0, 0), "vor der Bestätigung ist nichts gesendet")
    dialog().close()


def step_load_confirmed():
    check(dialog() is None and eq_writes() == (0, 0, 0, 0), "Abbrechen der Rückfrage lässt den Slot unberührt")
    app.window.activate_action("win.profile-load-0", GLib.Variant("s", memo["profile"]))
    settle()
    check(press(dialog(), "Überschreiben"), "Rückfrage bestätigt")


def step_loaded():
    state = model().device
    check(dialog() is None, "Rückfrage ist geschlossen")
    check((sent(0xCC18), sent(0xCC2B), sent(0xCC30)) == (10, 1, 1), f"genau 10 Bänder, Master-Gain und Name gesendet (cc18={sent(0xCC18)}, cc2b={sent(0xCC2B)}, cc30={sent(0xCC30)})")
    check(memory.payloads(0xCC1A) == [b"\x07"] and state.eq_preset == 7, "Slot 1 (Preset 7) wurde aktiviert")
    check(memory.bands[0] == raw(model().profiles[0]) and memory.master[0] == -3.3, "im Gerät steht die Kurve des Profils")
    check(memory.names[0] == b"Blessing" and state.slots[0].name == "Blessing", "ohne Namensspeicher steht der Name auf acht Zeichen gekürzt im Gerät")
    check(model().link_state(0) == "synced" and model().eq_view == ("preset", 7), "Slot und Profil sind verknüpft, die Ansicht zeigt den Slot")
    check(eq()._names_notice.get_visible(), "Hinweis auf den gekürzten Namen mit „Lange Namen einrichten“")
    check(memory.bands[1:] == UNTOUCHED and memory.names[1:] == [b"UserEq2", b"UserEq3"], "die anderen Slots sind unberührt")
    memo["bands"] = sent(0xCC18)


def linked():
    return model().library.find(memo["profile"])


def step_edit():
    check(sent(0xCC18) == memo["bands"], "die Oberfläche schreibt beim Anzeigen nichts zurück (kein Echo)")
    state = drag(2, 1000, 6.0)
    band = model().editor.profile.bands[2]
    check(state == Gtk.EventSequenceState.CLAIMED and band.freq == 1000 and band.gain == 6.0,
          f"Ziehen in der Kurve setzt Band 3 auf 1 kHz / +6 dB (ist {band.freq} Hz / {band.gain} dB)")
    drag(2, 5000, -3.0, shift=True)
    band = model().editor.profile.bands[2]
    check(band.freq == 1000 and band.gain == -3.0, "mit Umschalt ändert Ziehen nur den Gain")
    eq()._columns[0].scale.set_value(-2.5)
    check(model().editor.profile.bands[0].gain == -2.5 and eq()._selected == 0, "senkrechter Regler setzt den Gain und wählt das Band")
    eq()._freq.set_value(120)
    eq()._q.set_value(2.5)
    eq()._type.set_active_name("LOW_SHELF")
    band = model().editor.profile.bands[0]
    check((band.freq, band.q, band.type.name) == (120, 2.5, "LOW_SHELF"), "Felder für Frequenz, Güte und Filtertyp wirken auf das gewählte Band")
    eq()._preamp.set_value(-5.0)
    check(model().editor.profile.preamp == -5.0, "Preamp-Regler")
    model().auto_preamp()
    check(-12 <= model().editor.profile.preamp <= 0, "Preamp „Auto“ liefert einen Wert ≤ 0 dB")
    check(linked().same_curve(model().editor.profile), "das verknüpfte Profil der Bibliothek macht jede Änderung mit")


def step_synced():
    state = model().device
    check(state.pending_writes == 0 and model().link_state(0) == "synced", "nach dem Bearbeiten stimmen Gerät und Profil wieder überein")
    check(memory.bands[0] == raw(linked()) and memory.master[0] == linked().preamp, "im Gerät stehen genau die Werte des Profils")
    check(memory.bands[0][0] == (-25, 120, 250, 1) and memory.bands[0][2] == (-30, 1000, 100, 0), "Band 1 und 3 mit den eingestellten Werten")
    check(state.eq_enabled is True, "EQ-Status nach dem Schreiben nachgelesen: ein")
    check(not any(text.startswith("Der Verstärker hat einen Wert nicht übernommen") for text in toasts), "keine Abweichung beim Zurücklesen")
    click_row(eq()._device_list, lambda row: row.preset == 1)


def step_stock():
    editor = model().editor
    check(memory.payloads(0xCC1A)[-1] == b"\x01" and model().device.eq_preset == 1, "Klick auf „Pop“ aktiviert das feste Preset")
    check(editor.kind == "stock" and eq()._content.get_visible_child_name() == "stock", "ein festes Preset zeigt eine Erklärung statt einer Kurve")
    click_row(eq()._device_list, lambda row: row.preset == 7)


def step_before_lock():
    check(model().device.eq_preset == 7 and model().editor.kind == "slot", "zurück auf Slot 1")
    model().controller.set_eq_enabled(False)


def step_locked():
    check(model().eq_locked and eq()._lock_notice.get_visible(), "EQ aus → gesperrt, mit Hinweis")
    memo["locked"] = (model().device.slots[0], linked(), eq_writes(), list(memory.names))
    state = drag(4, 2000, 9.0)
    eq()._columns[5].scale.set_value(7.0)
    eq()._preamp.set_value(-9.0)
    eq()._gain.set_value(3.0)
    app.window.activate_action("win.eq-reset")
    check(state == Gtk.EventSequenceState.DENIED, "Ziehen wird im gesperrten Zustand abgelehnt")
    check(not eq()._strip.get_sensitive() and not eq()._detail.get_sensitive(), "Regler und Felder sind ausgegraut")
    for name in ("profile-load-0", "profile-load-1", "slot-rename", "setup-names"):
        check(not app.window.lookup_action(name).get_enabled(), f"Aktion „{name}“ ist abgeschaltet")
    check(not eq()._load.get_sensitive(), "„In den Verstärker laden“ ist ausgegraut")
    # Trotzdem versucht: Presetwechsel per Klick, Laden und Umbenennen über das Modell.
    click_row(eq()._device_list, lambda row: row.preset == 2)
    model().load_profile_to_slot(memo["profile"], 1)
    model().rename_slot(0, "Anders")
    model().setup_long_names()


def step_locked_result():
    slot, profile, writes, names = memo["locked"]
    check(model().device.slots[0] == slot and linked() == profile, "Slot und verknüpftes Profil unverändert")
    check(eq_writes() == writes, "kein EQ-Befehl gesendet, solange der EQ aus ist (kein cc18, cc2b, cc1a, cc30)")
    check(memory.bytes[gaia.GET_EQ_PRESET] == 7 and memory.names == names, "aktives Preset und Namen im Gerät unverändert")
    check(toasts.count(LOCKED) >= 4, "jeder Versuch wird mit dem Hinweis „Equalizer ist aus“ beantwortet")
    check(model().device.eq_enabled is False and memory.bytes[gaia.GET_EQ_ENABLED] == 0, "EQ ist am Gerät weiterhin aus")
    # Entwürfe in der Bibliothek gehen weiter.
    model().create_profile("Entwurf")
    settle()
    check(model().editor.kind == "profile" and model().editor.editable and eq()._strip.get_sensitive(), "ein neues Profil lässt sich auch bei ausgeschaltetem EQ bearbeiten")
    eq()._columns[3].scale.set_value(2.0)
    check(model().editor.profile.bands[3].gain == 2.0 and eq_writes() == writes, "… ohne dass etwas ins Gerät geht")
    model().delete_profile(model().eq_view[1])
    model().controller.set_eq_enabled(True)
    app.window.show_page("audio")


def audio():
    return page("audio")


def codec_row(bit):
    return next(row for value, row in audio()._codec_rows if value == bit)


def step_audio():
    state = model().device
    check(not model().eq_locked, "EQ wieder ein")
    check(audio()._balance.scale.get_value() == 0 and audio()._filters[1].has_css_class("chosen"), "Audio-Seite zeigt Balance Mitte und den Filter aus dem Gerät")
    check([bit for bit, row in audio()._codec_rows if row.get_active()] == [0x04] and state.codecs_enabled == 0x04, "Codec-Schalter zeigen die Auswahl des Geräts (LDAC)")
    check(audio()._active_codec.get_subtitle() == "LDAC", "aktiver Codec: LDAC")
    audio()._balance.scale.set_value(-4)
    audio()._filters[2].emit("clicked")
    audio()._language.set_selected(1)
    codec_row(0x02).set_active(True)
    settle()
    check(audio()._apply_codecs.get_visible(), "geänderte Codec-Auswahl zeigt „Auswahl übernehmen“")
    check(sent(0xCC28) == 0, "das Umlegen eines Codec-Schalters sendet noch nichts")
    audio()._apply_codecs.emit("activated")
    settle()
    check(isinstance(dialog(), Adw.AlertDialog) and sent(0xCC28) == 0, "Übernehmen fragt erst nach (Neustart des Verstärkers)")


def step_audio_cancel():
    check(memory.balance == b"\x00\x04" and model().device.balance == -4, "Balance: links +4 dB gesendet (cc0a 00 04)")
    check(memory.payloads(0xCC01) == [b"\x02"] and audio()._filters[2].has_css_class("chosen") and not audio()._filters[1].has_css_class("chosen"),
          "Klick auf die dritte Filterkarte sendet cc01 02 und markiert sie")
    check(memory.payloads(0xCC1C) == [b"\x02"], "Ansagesprache Chinesisch gesendet (cc1c 02)")
    dialog().close()
    settle()
    check(dialog() is None and sent(0xCC28) == 0, "Abbrechen sendet nichts")
    audio()._apply_codecs.emit("activated")
    settle()
    check(press(dialog(), "Übernehmen und neu starten"), "Rückfrage bestätigt")


def step_audio_restart():
    state = model().device
    check(memory.payloads(0xCC28) == [b"\x06"], "genau einmal cc28 06 (LDAC + AAC) gesendet")
    check(state.is_connected and not state.restarting, "nach dem Neustart des Geräts ist die App von selbst wieder verbunden")
    check((state.codecs_enabled, state.codecs_extra) == (0x06, 0) and codec_row(0x02).get_active(), "die neue Auswahl wurde zurückgelesen")
    check(not audio()._apply_codecs.get_visible(), "„Auswahl übernehmen“ ist wieder verschwunden")
    check("Codec-Auswahl übernommen" in toasts, "Meldung „Codec-Auswahl übernommen“")
    app.window.show_page("device")


def device_page():
    return page("device")


def step_device():
    texts = labels(device_page()._table)
    wanted = [text for row in button_rows(3) for text in row]
    check(device_page()._buttons.get_visible() and all(text in texts for text in wanted), "Tastentabelle zeigt die Bedienung der dritten Belegung")
    check("Ambient ein/aus (inoffiziell, von FiiO nicht dokumentiert)" in texts, "… samt dreimal Drücken links für Ambient")
    check(not device_page()._scheme_warning.get_visible(), "keine Warnung, solange die dritte Belegung gilt")
    check(not any("Belegung 3" in text or "Tastenbelegung 3" in text for text in labels(device_page())), "die Nummer der Belegung wird nicht angezeigt")
    device_page()._power_off.emit("activated")
    settle()
    check(isinstance(dialog(), Adw.AlertDialog) and sent(0xCC09) == 0, "„Verstärker ausschalten“ fragt erst nach")


def step_device_reset():
    dialog().close()
    settle()
    check(dialog() is None and sent(0xCC09) == 0, "Abbrechen sendet nichts")
    device_page()._reset.emit("activated")
    settle()
    question = dialog()
    check(isinstance(question, Adw.AlertDialog) and sent(0xCC07) == 0, "„Kopplung zurücksetzen“ fragt erst nach")
    check(not question.get_response_enabled("ok") and not press(question, "Kopplung zurücksetzen"), "der Knopf ist gesperrt, bis das Häkchen gesetzt ist")
    tick = question.get_extra_child()
    tick.set_active(True)
    check(question.get_response_enabled("ok"), "mit Häkchen ist er freigegeben")
    tick.set_active(False)
    check(not question.get_response_enabled("ok"), "ohne Häkchen wieder gesperrt")
    question.close()


def step_device_result():
    check(dialog() is None and sent(0xCC07) == 0 and sent(0xCC09) == 0, "ohne Bestätigung wurde weder ausgeschaltet noch die Kopplung gelöscht")
    check(model().device.is_connected, "die Verbindung steht weiter")
    app.window.show_page("ambient")
    model().controller.set_ambient_level(14)


def step_ambient_result():
    check(model().device.ambient_level == 14 and memory.ambient == 14, "Ambient-Pegel 14 gesetzt")
    app.model.controller._session.client._transport.press_ambient_button()


def step_button():
    check(model().device.ambient_level == 0 and model().settings.ambient_enabled is False, "Knopf am Gerät schaltet Ambient aus, die App zieht nach")
    fiio = [frame for frame in memory.received if frame.vendor == gaia.VENDOR_FIIO]
    check(all(frame.command & 0xFF00 == gaia.REQUEST and frame.command & 0xFF in gaia.ALLOWED
              and gaia.ALLOWED[frame.command & 0xFF](frame.payload) for frame in fiio),
          "über die ganze Sitzung gingen nur Befehle von der Whitelist raus")
    check(not any(frame.command == 0xCC15 and frame.payload for frame in fiio), "das Button-Schema wurde nie geschrieben")
    check(b"\x09" not in memory.payloads(0xCC1A), "UserEq3 wurde nie aktiviert")
    check(not any(frame.command == 0xCC01 and not frame.payload for frame in fiio), "cc01 ging nie ohne Payload raus")

    # Autostart-Eintrag (liegt im Wegwerf-Ordner)
    check(autostart.set_enabled(True) and autostart.is_enabled(), "Autostart-Eintrag angelegt")
    entry = (sandbox / "config" / "autostart" / f"{utws5.APP_ID}.desktop").read_text()
    check("--background" in entry and "Type=Application" in entry, "Autostart startet mit --background")
    autostart.set_enabled(False)
    check(not autostart.is_enabled(), "Autostart-Eintrag wieder entfernt")

    # Ein fremder Eintrag (Kopie des Starters, wie ihn GNOME Tweaks anlegt) gilt nicht als unser Autostart.
    foreign = sandbox / "config" / "autostart" / f"{utws5.APP_ID}.desktop"
    foreign.write_text("[Desktop Entry]\nType=Application\nName=UTWS Control\nExec=utws-control\n")
    check(not autostart.is_enabled() and autostart.has_foreign_entry(), "fremder Autostart-Eintrag ohne --background wird als solcher erkannt")
    autostart.set_enabled(True)
    check(autostart.is_enabled() and not autostart.has_foreign_entry(), "Einschalten ersetzt ihn durch den Hintergrundstart")
    autostart.set_enabled(False)

    # Voreinstellung, ohne dass etwas umgestellt wurde: Fenster schließen versteckt nur.
    check(model().settings.keep_running_on_close is True, "Voreinstellung: beim Schließen weiterlaufen")
    app.window.close()


def step_background():
    check(app.window is not None and not app.window.get_visible(), "Schließen versteckt das Fenster nur, die App läuft weiter")
    check(app.tray is not None and len(app.tray._registrations) == 2, "das Tray-Objekt bleibt am Bus angemeldet")
    check(model().device.is_connected, "die Verbindung bleibt dabei bestehen")
    app.activate()


def step_reopen():
    check(app.window.get_visible(), "erneutes Starten holt das Fenster zurück")
    stored = json.loads((sandbox / "config" / "utws-control" / "profiles.json").read_text())
    check([p["name"] for p in stored["profiles"]] == ["Blessing 2"] and len(stored["deleted"]) == 1, "Bibliothek samt Löschvermerk wurde auf die Platte geschrieben")
    settings = json.loads((sandbox / "config" / "utws-control" / "settings.json").read_text())
    check(settings["slot0_profile_id"] == memo["profile"] and "demo_mode" not in settings, "die Verknüpfung Slot 1 ↔ Profil ist gespeichert")
    app.window.show_page("device")
    device_page()._power_off.emit("activated")
    settle()
    check(press(dialog(), "Ausschalten"), "Ausschalten bestätigt")


def step_powered_off():
    state = model().device
    check(memory.payloads(0xCC09) == [b"\x03"], "nach der Bestätigung geht genau cc09 03 raus")
    check(not state.is_connected and state.error is None and "Der Verstärker wurde ausgeschaltet." in toasts, "die Verbindung endet ohne Fehlermeldung")
    check(sent(0xCC07) == 0, "die Kopplung wurde in der ganzen Sitzung nie zurückgesetzt")
    check(not device_page()._power_off.get_sensitive() and not device_page()._reset.get_sensitive(), "ohne Verbindung sind beide Knöpfe ausgegraut")
    memo["frames"] = len(memory.received)


def step_close_quits():
    check(len(memory.received) == memo["frames"] and not model().is_busy_connecting, "nach dem Ausschalten verbindet die App nicht von selbst neu")
    # Ausdrücklich abgeschaltet: dann beendet Schließen die App wirklich.
    model().update_settings(keep_running_on_close=False)
    memo["quit_expected"] = True
    app.window.close()


# Schritt und Wartezeit danach in Millisekunden (Vorgabe 1100: länger als Schreibabstand und Nachlesen zusammen).
steps = [step_start, step_import, step_after_import, step_load_confirmed, (step_loaded, 300), step_edit, step_synced, step_stock,
         step_before_lock, step_locked, step_locked_result, step_audio, (step_audio_cancel, 4000), step_audio_restart, step_device,
         step_device_reset, step_device_result, step_ambient_result, step_button, step_background, step_reopen, step_powered_off,
         (step_close_quits, 1100)]


def advance() -> bool:
    if not steps:
        # Der letzte Schritt muss die App von selbst beendet haben; hier anzukommen heißt, sie läuft noch.
        failures.append("Schließen hat die App trotz abgeschalteter Option nicht beendet")
        print("  FEHLER Schließen hat die App trotz abgeschalteter Option nicht beendet")
        app.quit()
        return False
    step = steps.pop(0)
    step, wait = step if isinstance(step, tuple) else (step, 1100)
    try:
        step()
    except Exception:
        import traceback
        traceback.print_exc()
        failures.append(step.__name__)
        print("  FEHLER Ausnahme in " + step.__name__)
    GLib.timeout_add(wait, advance)
    return False


def start() -> bool:
    if app.window is None or not app.model.device.is_connected or app.model.device.slots[1] is None:
        return True
    shown = app.window.toast
    app.window.toast = lambda text: (toasts.append(text), shown(text))[1]
    app.model.on_message = app.window.toast
    GLib.timeout_add(600, advance)
    return False


GLib.timeout_add(200, start)
GLib.timeout_add_seconds(90, lambda: (failures.append("Zeitüberschreitung"), print("  FEHLER Zeitüberschreitung"), app.quit(), False)[3])
app.run([sys.argv[0]])
check(memo.get("quit_expected") is True, "mit abgeschalteter Option beendet Schließen die App")
check(not steps, "alle Schritte sind gelaufen")
_sandbox.cleanup()
for line in warnings:
    print("GTK-Warnung:", line)
print("\nERGEBNIS:", "alles in Ordnung" if not failures and not warnings else f"{len(failures)} Fehler, {len(warnings)} Warnungen")
sys.exit(1 if failures or warnings else 0)
