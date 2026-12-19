"""Dialoge: Namen abfragen, Rückfragen, Import-Vorschau, AutoEq-Suche, Netzwerk-Abgleich, Gerätewahl, Protokoll, Tastenkürzel, Info."""
from __future__ import annotations

from typing import Callable

from gi.repository import Adw, Gdk, Gio, GLib, Gtk, Pango

import time

from .. import APP_ID, APP_NAME, VERSION, WEBSITE, sync
from ..i18n import _, ngettext
from ..model import AppModel, PendingImport, describe_note
from . import fmt
from .graph import EqGraph


def ask_name(parent: Gtk.Widget, heading: str, initial: str, confirm: str, on_done: Callable[[str], None],
             preview: Callable[[str], str] | None = None, body: str = "") -> Adw.AlertDialog:
    """Fragt einen Namen ab. `preview(text)` liefert einen Hinweis unter dem Feld, der beim Tippen mitläuft."""
    dialog = Adw.AlertDialog(heading=heading, body=body)
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    entry = Gtk.Entry(text=initial, activates_default=True, width_chars=32)
    entry.update_property([Gtk.AccessibleProperty.LABEL], [_("Name")])
    box.append(entry)
    hint = Gtk.Label(xalign=0, wrap=True, max_width_chars=40, css_classes=["dim-label", "caption"], visible=preview is not None)
    box.append(hint)
    dialog.set_extra_child(box)
    dialog.add_response("cancel", _("Abbrechen"))
    dialog.add_response("ok", confirm)
    dialog.set_response_appearance("ok", Adw.ResponseAppearance.SUGGESTED)
    dialog.set_default_response("ok")
    dialog.set_close_response("cancel")

    def changed(_entry=None) -> None:
        text = entry.get_text().strip()
        dialog.set_response_enabled("ok", bool(text))
        if preview is not None:
            hint.set_label(preview(text))

    entry.connect("changed", changed)
    changed()

    def response(_dialog, name: str) -> None:
        text = entry.get_text().strip()
        if name == "ok" and text:
            on_done(text)

    dialog.connect("response", response)
    dialog.present(parent)
    entry.grab_focus()
    return dialog


def confirm(parent: Gtk.Widget, heading: str, body: str, action: str, on_confirm: Callable[[], None],
            destructive: bool = False, acknowledge: str | None = None) -> Adw.AlertDialog:
    """Rückfrage. Mit `acknowledge` muss zuerst ein Häkchen gesetzt werden, bevor der Knopf freigegeben wird."""
    dialog = Adw.AlertDialog(heading=heading, body=body)
    dialog.add_response("cancel", _("Abbrechen"))
    dialog.add_response("ok", action)
    dialog.set_response_appearance("ok", Adw.ResponseAppearance.DESTRUCTIVE if destructive else Adw.ResponseAppearance.SUGGESTED)
    dialog.set_default_response("cancel" if destructive else "ok")
    dialog.set_close_response("cancel")
    if acknowledge is not None:
        check = Gtk.CheckButton(halign=Gtk.Align.START)
        check.set_child(Gtk.Label(label=acknowledge, wrap=True, xalign=0, max_width_chars=40))
        check.connect("toggled", lambda button: dialog.set_response_enabled("ok", button.get_active()))
        dialog.set_extra_child(check)
        dialog.set_response_enabled("ok", False)
    dialog.connect("response", lambda _d, response: on_confirm() if response == "ok" else None)
    dialog.present(parent)
    return dialog


def confirm_delete(parent: Gtk.Widget, name: str, on_confirm: Callable[[], None]) -> Adw.AlertDialog:
    return confirm(parent, _("Profil löschen?"),
                   _("„{name}“ wird aus der Bibliothek entfernt – auch auf den Geräten, mit denen abgeglichen wird. "
                     "Was im Verstärker gespeichert ist, bleibt dort.").format(name=name),
                   _("Löschen"), on_confirm, destructive=True)


def import_preview(parent: Gtk.Widget, model: AppModel, pending: PendingImport) -> Adw.AlertDialog:
    """Zeigt, was importiert würde – Kurve, Hinweise, Name – bevor etwas gespeichert wird."""
    profiles = pending.result.profiles
    single = len(profiles) == 1
    dialog = Adw.AlertDialog(heading=_("Profil importieren") if single
                             else ngettext("%d Profil importieren", "%d Profile importieren", len(profiles)))
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, width_request=380)

    entry = None
    if single:
        profile = profiles[0]
        graph = EqGraph(interactive=False)
        graph.set_state(profile.bands, profile.preamp)
        frame = Gtk.Box(css_classes=["eq-frame"])
        frame.append(graph)
        box.append(frame)
        summary = _("Preamp {gain}").format(gain=fmt.gain(profile.preamp))
        if profile.source:
            summary = f"{profile.source} · {summary}"
        box.append(Gtk.Label(label=summary, xalign=0, wrap=True, css_classes=["dim-label", "caption"]))
        entry = Gtk.Entry(text=pending.suggested_name, activates_default=True)
        entry.update_property([Gtk.AccessibleProperty.LABEL], [_("Name")])
        box.append(entry)
    else:
        names = Gtk.Label(label="\n".join("• " + p.name for p in profiles[:12]) + ("\n…" if len(profiles) > 12 else ""), xalign=0, wrap=True)
        box.append(names)

    for note in pending.result.notes:
        row = Gtk.Box(spacing=8)
        row.append(Gtk.Image(icon_name="dialog-information-symbolic", valign=Gtk.Align.START))
        row.append(Gtk.Label(label=describe_note(note), wrap=True, xalign=0, hexpand=True, max_width_chars=46))
        box.append(row)
    box.append(Gtk.Label(label=_("Das Profil kommt in die Bibliothek. In den Verstärker lädst du es von dort mit „In Slot laden“."),
                         wrap=True, xalign=0, max_width_chars=46, css_classes=["dim-label"]))

    dialog.set_extra_child(box)
    dialog.add_response("cancel", _("Abbrechen"))
    dialog.add_response("import", _("Importieren"))
    dialog.set_response_appearance("import", Adw.ResponseAppearance.SUGGESTED)
    dialog.set_default_response("import")
    dialog.set_close_response("cancel")

    def response(_dialog, name: str) -> None:
        if name == "import":
            model.confirm_import(entry.get_text() if entry is not None else "")
        else:
            model.cancel_import()

    dialog.connect("response", response)
    dialog.present(parent)
    if entry is not None:
        entry.grab_focus()
    return dialog


class AutoEqDialog(Adw.Dialog):
    """Suche in der AutoEq-Datenbank; ein Klick auf einen Treffer lädt das Profil zur Vorschau."""

    def __init__(self, model: AppModel) -> None:
        super().__init__(title=_("AutoEq-Datenbank"), content_width=560, content_height=640)
        self._model = model
        self._shown = None

        view = Adw.ToolbarView()
        view.add_top_bar(Adw.HeaderBar())
        self._search = Gtk.SearchEntry(placeholder_text=_("Kopfhörer suchen"), hexpand=True, search_delay=150)
        self._search.connect("search-changed", lambda entry: model.search_autoeq(entry.get_text()))
        bar = Gtk.Box(margin_start=12, margin_end=12, margin_bottom=8)
        bar.append(Adw.Clamp(maximum_size=460, child=self._search, hexpand=True))
        view.add_top_bar(bar)

        self._stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        self._stack.add_named(Adw.StatusPage(
            icon_name="system-search-symbolic", title=_("Fertige Korrekturen für tausende Kopfhörer"),
            description=_("Gib mindestens zwei Zeichen ein, z. B. „Blessing 2“. Viele Modelle gibt es mehrfach – je Messquelle ein Eintrag, "
                          "u. a. nach Messungen von crinacle und oratory1990.")), "intro")
        self._stack.add_named(Adw.StatusPage(icon_name="edit-find-symbolic", title=_("Kein Treffer")), "none")
        self._stack.add_named(Adw.StatusPage(
            icon_name="network-offline-symbolic", title=_("Datenbank nicht erreichbar"), description=_("Prüfe die Internetverbindung.")), "error")
        self._stack.add_named(Adw.Spinner(halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER, width_request=40, height_request=40), "loading")
        self._list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["boxed-list"], valign=Gtk.Align.START,
                                 margin_top=6, margin_bottom=18, margin_start=12, margin_end=12)
        self._list.connect("row-activated", lambda _list, row: model.import_autoeq(row.entry))
        self._stack.add_named(Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, child=Adw.Clamp(maximum_size=560, child=self._list)), "results")
        view.set_content(self._stack)
        self.set_child(view)

        unsubscribe = model.subscribe(self.refresh)
        self.connect("closed", lambda _d: unsubscribe())
        model.search_autoeq("")
        self.refresh()

    def present(self, parent) -> None:
        super().present(parent)
        self._search.grab_focus()

    def refresh(self) -> None:
        state = self._model.autoeq
        if state.failed:
            page = "error"
        elif state.loading and not state.results:
            page = "loading"
        elif state.results:
            page = "results"
        elif len(state.query.strip()) >= 2:
            page = "none"
        else:
            page = "intro"
        if state.results is not self._shown:
            self._shown = state.results
            self._list.remove_all()
            for entry in state.results:
                row = Adw.ActionRow(title=GLib.markup_escape_text(entry.name), subtitle=GLib.markup_escape_text(entry.source), activatable=True)
                row.add_suffix(Gtk.Image(icon_name="folder-download-symbolic"))
                row.entry = entry
                self._list.append(row)
        self._list.set_sensitive(not state.loading)
        self._stack.set_visible_child_name(page)


class DevicePickerDialog(Adw.Dialog):
    def __init__(self, model: AppModel) -> None:
        super().__init__(title=_("Gekoppelte Geräte"), content_width=440, content_height=460)
        self._model = model
        view = Adw.ToolbarView()
        view.add_top_bar(Adw.HeaderBar())
        devices = model.paired_devices()
        if devices:
            group = Adw.PreferencesGroup(description=_("Wähle deinen UTWS5 aus den Geräten, die mit diesem Rechner gekoppelt sind."))
            for device in devices:
                subtitle = device.address + (" · " + _("verbunden") if device.connected else "")
                row = Adw.ActionRow(title=GLib.markup_escape_text(device.name), subtitle=subtitle, activatable=True)
                row.add_prefix(Gtk.Image(icon_name="audio-headphones-symbolic" if device.looks_like_utws else "bluetooth-symbolic"))
                if model.settings.device_address == device.address:
                    row.add_suffix(Gtk.Image(icon_name="object-select-symbolic"))
                row.connect("activated", self._chosen, device)
                group.add(row)
            page = Adw.PreferencesPage()
            page.add(group)
            view.set_content(page)
        else:
            status = Adw.StatusPage(
                icon_name="bluetooth-disconnected-symbolic", title=_("Kein gekoppeltes Gerät"),
                description=_("Kopple den UTWS5 zuerst in den Bluetooth-Einstellungen dieses Rechners."))
            button = Gtk.Button(label=_("Bluetooth-Einstellungen"), halign=Gtk.Align.CENTER, css_classes=["pill"])
            button.connect("clicked", lambda _b: open_bluetooth_settings())
            status.set_child(button)
            view.set_content(status)
        self.set_child(view)

    def _chosen(self, _row, device) -> None:
        self.close()
        self._model.select_device(device.name, device.address)


def open_bluetooth_settings() -> None:
    try:
        Gio.Subprocess.new(["gnome-control-center", "bluetooth"], Gio.SubprocessFlags.NONE)
    except GLib.Error:
        pass


class LogDialog(Adw.Dialog):
    """Die letzten GAIA-Frames in beiden Richtungen."""

    def __init__(self, model: AppModel, toast: Callable[[str], None]) -> None:
        super().__init__(title=_("Protokoll"), content_width=720, content_height=560)
        self._model = model
        self._version = -1
        view = Adw.ToolbarView()
        header = Adw.HeaderBar()
        copy = Gtk.Button(icon_name="edit-copy-symbolic", tooltip_text=_("Alles kopieren"))
        clear = Gtk.Button(icon_name="edit-clear-all-symbolic", tooltip_text=_("Leeren"))
        header.pack_start(copy)
        header.pack_start(clear)
        view.add_top_bar(header)

        self._text = Gtk.TextView(editable=False, cursor_visible=False, monospace=True, css_classes=["log-view"], wrap_mode=Gtk.WrapMode.NONE)
        self._scroller = Gtk.ScrolledWindow(child=self._text)
        self._empty = Adw.StatusPage(icon_name="utilities-terminal-symbolic", title=_("Noch keine Frames"))
        self._stack = Gtk.Stack()
        self._stack.add_named(self._empty, "empty")
        self._stack.add_named(self._scroller, "log")
        view.set_content(self._stack)
        self.set_child(view)

        def copy_all(_button) -> None:
            Gdk.Display.get_default().get_clipboard().set("\n".join(model.controller.log))
            toast(_("Protokoll kopiert"))

        copy.connect("clicked", copy_all)
        clear.connect("clicked", lambda _b: model.controller.clear_log())
        unsubscribe = model.subscribe(self.refresh)
        self.connect("closed", lambda _d: unsubscribe())
        self.refresh()

    def refresh(self) -> None:
        controller = self._model.controller
        if controller.log_version == self._version:
            return
        self._version = controller.log_version
        lines = controller.log
        self._stack.set_visible_child_name("log" if lines else "empty")
        adjustment = self._scroller.get_vadjustment()
        at_end = adjustment.get_value() >= adjustment.get_upper() - adjustment.get_page_size() - 40
        self._text.get_buffer().set_text("\n".join(lines))
        if at_end:
            GLib.idle_add(lambda: adjustment.set_value(adjustment.get_upper()) and False)


def _ago(when: float) -> str:
    seconds = max(0, int(time.time() - when))
    if seconds < 60:
        return _("gerade eben")
    if seconds < 3600:
        return ngettext("vor %d Minute", "vor %d Minuten", seconds // 60)
    return ngettext("vor %d Stunde", "vor %d Stunden", seconds // 3600)


class SyncDialog(Adw.Dialog):
    """Abgleich der Bibliothek mit anderen UTWS-Control-Apps im lokalen Netz."""

    def __init__(self, model: AppModel, window) -> None:
        super().__init__(title=_("Bibliothek abgleichen"), content_width=520, content_height=620)
        self._model = model
        self._window = window
        self._guard = False
        self._peer_rows: list[Gtk.Widget] = []
        view = Adw.ToolbarView()
        view.add_top_bar(Adw.HeaderBar())
        page = Adw.PreferencesPage()

        main = Adw.PreferencesGroup(
            description=_("Hält die Profile der Bibliothek auf allen Geräten gleich, auf denen UTWS Control im selben Netz läuft – "
                          "Telefon und Rechner. Abgeglichen wird von selbst, sobald sich die Geräte sehen oder sich etwas ändert. "
                          "Was in den Slots des Verstärkers steht, lesen ohnehin alle Geräte direkt aus dem Verstärker."))
        self._enabled = Adw.SwitchRow(title=_("Im lokalen Netz abgleichen"))
        self._enabled.connect("notify::active", lambda row, _p: None if self._guard else model.set_sync_enabled(row.get_active()))
        main.add(self._enabled)
        page.add(main)

        self._code_group = Adw.PreferencesGroup(
            title=_("Sync-Code"),
            description=_("Nur Geräte mit demselben Code gleichen miteinander ab. Trage diesen Code auf den anderen Geräten ein – "
                          "oder übernimm hier den Code eines anderen Geräts."))
        self._code = Adw.ActionRow(title=_("Code dieses Geräts"), subtitle_selectable=True)
        self._code.add_css_class("property")
        copy = Gtk.Button(icon_name="edit-copy-symbolic", valign=Gtk.Align.CENTER, css_classes=["flat"], tooltip_text=_("Code kopieren"))
        copy.connect("clicked", self._copy_code)
        self._code.add_suffix(copy)
        enter = Adw.ButtonRow(title=_("Code eines anderen Geräts eingeben …"), start_icon_name="document-edit-symbolic")
        enter.connect("activated", self._enter_code)
        fresh = Adw.ButtonRow(title=_("Neuen Code erzeugen …"), start_icon_name="view-refresh-symbolic")
        fresh.connect("activated", self._new_code)
        for row in (self._code, enter, fresh):
            self._code_group.add(row)
        page.add(self._code_group)

        self._peers = Adw.PreferencesGroup(title=_("Gefundene Geräte"))
        self._now = Adw.ButtonRow(title=_("Jetzt abgleichen"), start_icon_name="emblem-synchronizing-symbolic")
        self._now.connect("activated", lambda _row: model.sync_now())
        page.add(self._peers)
        actions = Adw.PreferencesGroup()
        actions.add(self._now)
        self._actions = actions
        page.add(actions)

        view.set_content(page)
        self.set_child(view)
        unsubscribe = model.subscribe(self.refresh)
        self.connect("closed", lambda _d: unsubscribe())
        self.refresh()

    @staticmethod
    def _note_row(text: str) -> Adw.ActionRow:
        row = Adw.ActionRow(title=GLib.markup_escape_text(text), title_lines=4)
        row.add_css_class("dim-label")
        return row

    def _copy_code(self, _button) -> None:
        Gdk.Display.get_default().get_clipboard().set(sync.format_code(self._model.settings.sync_code))
        self._window.toast(_("Code kopiert"))

    def _enter_code(self, _row) -> None:
        def preview(text: str) -> str:
            return "" if sync.normalize_code(text) else _("Der Code hat zehn Zeichen, zum Beispiel K7PQ2-XM4WD.")

        def done(text: str) -> None:
            if not self._model.set_sync_code(text):
                self._window.toast(_("Das ist kein gültiger Sync-Code."))

        ask_name(self, _("Code eines anderen Geräts"), "", _("Übernehmen"), done, preview=preview)

    def _new_code(self, _row) -> None:
        confirm(self, _("Neuen Code erzeugen?"),
                _("Dieses Gerät gleicht danach nur noch mit Geräten ab, auf denen der neue Code eingetragen ist."),
                _("Erzeugen"), lambda: self._model.set_sync_code(None))

    def refresh(self) -> None:
        model = self._model
        settings = model.settings
        service = model.sync
        self._guard = True
        self._enabled.set_active(settings.sync_enabled)
        self._guard = False
        running = service.running
        self._code_group.set_visible(settings.sync_enabled)
        self._peers.set_visible(settings.sync_enabled)
        self._actions.set_visible(settings.sync_enabled)
        self._code.set_subtitle(sync.format_code(settings.sync_code))

        for row in self._peer_rows:
            self._peers.remove(row)
        self._peer_rows.clear()
        problems = {
            "auth": _("Der Sync-Code stimmt nicht überein"),
            "version": _("Andere Programmversion – bitte beide Apps aktualisieren"),
            "format": _("Unverständliche Antwort"),
            "network": _("Nicht erreichbar"),
        }
        peers = service.peers
        for peer in peers:
            if peer.problem is not None:
                subtitle = problems.get(peer.problem, peer.problem)
            elif peer.last_sync is not None:
                subtitle = _("Abgeglichen {when}").format(when=_ago(peer.last_sync))
            else:
                subtitle = _("Gefunden, noch nicht abgeglichen")
            if not peer.present:
                subtitle += " · " + _("gerade nicht im Netz")
            row = Adw.ActionRow(title=GLib.markup_escape_text(peer.name), subtitle=GLib.markup_escape_text(subtitle))
            row.add_prefix(Gtk.Image(icon_name="computer-symbolic"))
            row.add_suffix(Gtk.Image(icon_name="dialog-warning-symbolic" if peer.problem else "object-select-symbolic",
                                     css_classes=["warning"] if peer.problem else ["success"]))
            self._peer_rows.append(row)
        if not peers:
            if not running and settings.sync_enabled:
                text = _("Der Abgleich konnte nicht gestartet werden.")
            elif service.discovery_failed:
                text = _("Die Geräteerkennung ist nicht verfügbar. Dafür muss der Dienst avahi-daemon laufen.")
            else:
                text = _("Noch kein anderes Gerät gefunden. Öffne UTWS Control auf dem anderen Gerät im selben Netz und trage dort denselben Code ein.")
            self._peer_rows.append(self._note_row(text))
        if service.foreign:
            self._peer_rows.append(self._note_row(
                ngettext("%d weiteres Gerät mit anderem Code in der Nähe", "%d weitere Geräte mit anderem Code in der Nähe", service.foreign)))
        for row in self._peer_rows:
            self._peers.add(row)
        self._now.set_sensitive(running and any(peer.present for peer in peers))


def shortcuts_dialog() -> Adw.ShortcutsDialog:
    dialog = Adw.ShortcutsDialog()
    sections = (
        (_("Allgemein"), (
            (_("Übersicht, Ambient, Equalizer, Audio, Gerät"), "<Control>1 <Control>2 <Control>3 <Control>4 <Control>5"),
            (_("Neu vom Gerät lesen"), "<Control>r"),
            (_("Tastenkürzel"), "<Control>question"),
            (_("Beenden"), "<Control>q"),
        )),
        (_("Equalizer"), (
            (_("Neues Profil"), "<Control>n"),
            (_("AutoEq-Datenbank durchsuchen"), "<Control>f"),
            (_("Datei importieren"), "<Control>o"),
            (_("Aus Zwischenablage importieren"), "<Control><Shift>v"),
            (_("Alle Profile sichern"), "<Control>s"),
            (_("Equalizer ein/aus"), "<Control>e"),
        )),
        (_("In der Kurve"), (
            (_("Gain des gewählten Bandes"), "Up Down"),
            (_("Frequenz des gewählten Bandes"), "Left Right"),
            (_("Größere Schritte"), "<Shift>Up <Shift>Right"),
            (_("Nächstes / vorheriges Band"), "Page_Down Page_Up"),
        )),
    )
    for title, items in sections:
        section = Adw.ShortcutsSection(title=title)
        for label, accelerator in items:
            section.add(Adw.ShortcutsItem(title=label, accelerator=accelerator))
        dialog.add(section)
    return dialog


def about_dialog() -> Adw.AboutDialog:
    return Adw.AboutDialog(
        application_name=APP_NAME,
        application_icon=APP_ID,
        version=VERSION,
        comments=_("Steuerung für den FiiO UTWS5 (2025): Ambient-Modus, parametrischer Equalizer mit Presets und Profilen, "
                   "Codecs, DAC-Filter, Lautstärken und Geräteeinstellungen.") + "\n\n"
                 + _("Eigene, inoffizielle App. Sie spricht das Gerät direkt über Bluetooth an und sendet nur Befehle, "
                     "die per Mitschnitt gesichert sind."),
        developer_name="OMNIDROID2995",
        website=WEBSITE,
        license_type=Gtk.License.GPL_3_0_ONLY,
    )
