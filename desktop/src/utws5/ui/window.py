"""Das Hauptfenster: Seitenleiste mit Gerät und Navigation, rechts die gewählte Seite."""
from __future__ import annotations

from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from .. import APP_NAME, eqio, gaia
from ..i18n import _
from ..model import AppModel, PendingImport
from . import dialogs, fmt
from .ambient import AmbientPage
from .audio import AudioPage
from .device import DevicePage
from .eq import EqPage
from .home import HomePage
from .intro import IntroOverlay
from .widgets import battery_icon, keep_left_to_right, side_badge

PAGE_NAMES = ("home", "ambient", "eq", "audio", "device")


def pages() -> tuple[tuple[str, str, str], ...]:
    """Name, Titel und Icon der Seiten – als Funktion, damit die Titel in der gewählten Sprache entstehen."""
    return (
        ("home", _("Übersicht"), "go-home-symbolic"),
        ("ambient", _("Ambient"), "fiio-ambient-symbolic"),
        ("eq", _("Equalizer"), "fiio-equalizer-symbolic"),
        ("audio", _("Audio"), "audio-speakers-symbolic"),
        ("device", _("Gerät"), "audio-headphones-symbolic"),
    )


class Window(Adw.ApplicationWindow):
    def __init__(self, application: Adw.Application, model: AppModel, intro: bool = False) -> None:
        settings = model.settings
        super().__init__(application=application, title=APP_NAME,
                         default_width=settings.window_width, default_height=settings.window_height,
                         width_request=360, height_request=420)
        if settings.window_maximized:
            self.maximize()
        self._model = model
        self._import_dialog = None
        self._autoeq_dialog = None
        self._banner_action = None

        # ------------------------------------------------------------------ Seiten
        self._stack = Adw.ViewStack()
        self._home = HomePage(model, self.show_page, self.show_computer_codec)
        self._eq = EqPage(model, self)
        self._audio = AudioPage(model, self)
        self._pages = pages()
        widgets = {"home": self._home, "ambient": AmbientPage(model), "eq": self._eq, "audio": self._audio,
                   "device": DevicePage(model, self)}
        for name, title, icon in self._pages:
            self._stack.add_titled_with_icon(widgets[name], name, title, icon)

        # ------------------------------------------------------------- Seitenleiste
        menu = Gio.Menu()
        menu.append(_("Neu vom Gerät lesen"), "win.refresh")
        section = Gio.Menu()
        section.append(_("Tastenkürzel"), "app.shortcuts")
        section.append(_("Info zu {app}").format(app=APP_NAME), "app.about")
        section.append(_("Beenden"), "app.quit")
        menu.append_section(None, section)
        sidebar_header = Adw.HeaderBar()
        sidebar_header.pack_end(Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu, primary=True, tooltip_text=_("Hauptmenü")))

        self._switcher = Adw.ViewSwitcherSidebar(stack=self._stack)
        self._switcher.connect("activated", lambda *_: self._split.set_show_content(True))

        sidebar = Adw.ToolbarView()
        sidebar.add_top_bar(sidebar_header)
        sidebar.add_top_bar(self._build_device_card())
        sidebar.set_content(self._switcher)
        sidebar.add_bottom_bar(self._build_link_bar())

        # ------------------------------------------------------------------ Inhalt
        self._banner = Adw.Banner()
        self._banner.connect("button-clicked", lambda _b: self._banner_action() if self._banner_action else None)
        content = Adw.ToolbarView()
        content.add_top_bar(Adw.HeaderBar())
        content.add_top_bar(self._banner)
        content.set_content(self._stack)
        self._content_page = Adw.NavigationPage(title=self._pages[0][1], child=content)
        self._stack.connect("notify::visible-child-name", self._page_changed)

        self._split = Adw.NavigationSplitView(min_sidebar_width=230, max_sidebar_width=280, sidebar_width_fraction=0.24)
        self._split.set_sidebar(Adw.NavigationPage(title=APP_NAME, child=sidebar))
        self._split.set_content(self._content_page)

        self._toasts = Adw.ToastOverlay(child=self._split)
        self.set_content(IntroOverlay(self._toasts) if intro else self._toasts)

        # Mittlere Breite: Profilliste des Equalizers wird zum Überlagern eingeklappt, Übersicht einspaltig.
        medium = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("max-width: 980sp"))
        medium.add_setter(self._eq.split, "collapsed", True)
        medium.connect("apply", lambda _b: self._home.set_narrow(True))
        medium.connect("unapply", lambda _b: self._home.set_narrow(False))
        self.add_breakpoint(medium)
        # Schmal (z. B. gekachelt auf einem halben Bildschirm): auch die Seitenleiste wird zur eigenen Ebene.
        narrow = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("max-width: 700sp"))
        narrow.add_setter(self._eq.split, "collapsed", True)
        narrow.add_setter(self._split, "collapsed", True)
        narrow.add_setter(self._switcher, "mode", Adw.SidebarMode.PAGE)
        narrow.connect("apply", lambda _b: self._home.set_narrow(True))
        narrow.connect("unapply", lambda _b: self._home.set_narrow(False))
        self.add_breakpoint(narrow)

        self._install_actions()

        # Dateien aufs Fenster ziehen = importieren
        drop = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        drop.connect("drop", self._dropped)
        self.add_controller(drop)

        model.on_message = self.toast
        model.on_import_preview = self._show_import_preview
        self.connect("close-request", self._closing)
        model.subscribe(self.refresh)
        self.refresh()

    # ------------------------------------------------------------------ Seitenleiste

    def _build_device_card(self) -> Gtk.Widget:
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, css_classes=["device-card"])
        head = Gtk.Box(spacing=10)
        head.append(Gtk.Image(icon_name="fiio-earhooks-symbolic", pixel_size=24))
        titles = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True)
        self._card_name = Gtk.Label(xalign=0, ellipsize=3, css_classes=["heading"])
        self._card_status = Gtk.Label(xalign=0, ellipsize=3, css_classes=["dim-label", "caption"])
        titles.append(self._card_name)
        titles.append(self._card_status)
        head.append(titles)
        card.append(head)

        self._card_battery = Gtk.Box(spacing=6)
        self._battery_labels = {}
        for side in ("L", "R"):
            self._card_battery.append(side_badge(side, small=True))
            label = Gtk.Label(css_classes=["numeric", "caption"], xalign=0, hexpand=True)
            self._battery_labels[side] = label
            self._card_battery.append(label)
        keep_left_to_right(self._card_battery)
        card.append(self._card_battery)
        return card

    def _build_link_bar(self) -> Gtk.Widget:
        bar = Gtk.Box(spacing=8, margin_top=8, margin_bottom=10, margin_start=14, margin_end=10)
        self._dot = Gtk.Box(css_classes=["status-dot"], valign=Gtk.Align.CENTER)
        self._link_label = Gtk.Label(xalign=0, hexpand=True, ellipsize=3)
        self._link_spinner = Adw.Spinner(visible=False)
        self._link_button = Gtk.Button(css_classes=["flat"])
        self._link_button.connect("clicked", lambda _b: self._toggle_link())
        for child in (self._dot, self._link_label, self._link_spinner, self._link_button):
            bar.append(child)
        return bar

    def _toggle_link(self) -> None:
        model = self._model
        if model.device.is_connected or model.is_busy_connecting:
            model.disconnect()
        elif not model.has_device:
            self.activate_action("win.choose-device")
        else:
            model.connect()

    # ----------------------------------------------------------------------- Aktionen

    def _install_actions(self) -> None:
        model = self._model

        def add(name: str, handler, parameter: str | None = None) -> Gio.SimpleAction:
            action = Gio.SimpleAction.new(name, GLib.VariantType(parameter) if parameter else None)
            action.connect("activate", lambda _a, value: handler(value.get_string()) if parameter else handler())
            self.add_action(action)
            return action

        add("show-page", self.show_page, "s")
        add("refresh", model.refresh)
        add("choose-device", lambda: dialogs.DevicePickerDialog(model).present(self))
        add("show-log", lambda: dialogs.LogDialog(model, self.toast).present(self))
        add("toggle-eq", self._toggle_eq)

        add("new-profile", lambda: dialogs.ask_name(self, _("Neues Profil"), _("Mein Profil"), _("Anlegen"), model.create_profile))
        add("import-autoeq", self._open_autoeq)
        add("import-file", self._import_file)
        add("import-clipboard", self._import_clipboard)
        add("export-all", self._export_all)
        add("eq-reset", model.reset_to_flat)
        add("sync", lambda: dialogs.SyncDialog(model, self).present(self))

        add("slot-rename", lambda slot: self._rename_slot(int(slot)), "s")
        add("slot-save", lambda slot: model.save_slot_to_library(int(slot)), "s")
        add("setup-names", self._setup_names)
        for slot in range(gaia.EQ_SLOTS):
            add(f"profile-load-{slot}", lambda pid, slot=slot: self._load_to_slot(pid, slot), "s")

        add("profile-rename", self._rename, "s")
        add("profile-duplicate", self._duplicate, "s")
        add("profile-delete", self._delete, "s")
        add("profile-export-text", lambda pid: self._export_profile(pid, "txt"), "s")
        add("profile-export-json", lambda pid: self._export_profile(pid, "json"), "s")
        add("profile-copy-text", self._copy_profile, "s")

    def _profile(self, profile_id: str):
        return self._model.library.find(profile_id)

    def _load_to_slot(self, profile_id: str, slot: int) -> None:
        """Lädt ein Profil in einen Slot – mit Rückfrage, wenn dort etwas steht, das sonst nirgends gesichert ist."""
        model = self._model
        profile = self._profile(profile_id)
        if profile is None:
            return
        if model.device.is_connected and not model.eq_locked and model.link_state(slot) == "none" \
                and not model.device.slots[slot].as_profile().is_flat:
            dialogs.confirm(
                self, _("Slot {number} überschreiben?").format(number=slot + 1),
                _("In diesem Slot steht „{name}“. Dieser EQ ist nicht in der Bibliothek gesichert und geht beim Überschreiben verloren.")
                .format(name=model.slot_title(slot)),
                _("Überschreiben"), lambda: model.load_profile_to_slot(profile_id, slot), destructive=True)
        else:
            model.load_profile_to_slot(profile_id, slot)

    def _rename_slot(self, slot: int) -> None:
        model = self._model
        if not model.device.is_connected:
            return
        if model.eq_locked:
            self.toast(model.locked_message())
            return

        def preview(text: str) -> str:
            stored = model.stored_slot_name(text)
            if not text or stored == text:
                return ""
            if model.device.names_scheme != 2:
                return _("Im Verstärker steht dann „{name}“. Ohne eingerichtete lange Namen fasst ein Slot nur acht Zeichen.").format(name=stored)
            return _("Im Verstärker steht dann „{name}“ – mehr passt nicht in den Namensspeicher.").format(name=stored)

        dialogs.ask_name(self, _("Slot {number} umbenennen").format(number=slot + 1), model.slot_title(slot), _("Umbenennen"),
                         lambda name: model.rename_slot(slot, name), preview=preview)

    def _setup_names(self) -> None:
        dialogs.confirm(
            self, _("Lange Namen einrichten?"),
            _("Von Haus aus fasst der Name eines Slots nur acht Zeichen. UTWS Control kann längere Namen speichern, indem es den "
              "dritten Slot des Verstärkers (UserEq3) als Namensspeicher benutzt. Was dort als EQ steht, wird dabei überschrieben; "
              "als Preset wird UserEq3 von dieser App nie angeboten oder aktiviert.") + "\n\n"
            + _("Die Original-App von FiiO zeigt für diesen Slot danach den Namen „NameExt2“ und unsinnige Bandwerte – "
                "dort bitte nicht verändern."),
            _("Einrichten"), self._model.setup_long_names)

    def show_page(self, name: str) -> None:
        self._stack.set_visible_child_name(name)
        self._split.set_show_content(True)

    def show_computer_codec(self) -> None:
        self.show_page("audio")
        self._audio.reveal_system_audio()

    def _page_changed(self, *_args) -> None:
        name = self._stack.get_visible_child_name()
        self._content_page.set_title(next((title for key, title, _icon in self._pages if key == name), APP_NAME))

    def _toggle_eq(self) -> None:
        state = self._model.device
        if state.is_connected and state.eq_enabled is not None:
            self._model.controller.set_eq_enabled(not state.eq_enabled)

    def _rename(self, profile_id: str) -> None:
        profile = self._profile(profile_id)
        if profile:
            dialogs.ask_name(self, _("Profil umbenennen"), profile.name, _("Umbenennen"), lambda name: self._model.rename_profile(profile_id, name))

    def _duplicate(self, profile_id: str) -> None:
        profile = self._profile(profile_id)
        if profile:
            dialogs.ask_name(self, _("Profil duplizieren"), _("{name} (Kopie)").format(name=profile.name), _("Duplizieren"),
                             lambda name: self._model.duplicate_profile(profile_id, name))

    def _delete(self, profile_id: str) -> None:
        profile = self._profile(profile_id)
        if profile:
            dialogs.confirm_delete(self, profile.name, lambda: self._model.delete_profile(profile_id))

    def _copy_profile(self, profile_id: str) -> None:
        profile = self._profile(profile_id)
        if profile:
            self.get_clipboard().set(eqio.to_parametric_text(profile))
            self.toast(_("Filterliste kopiert"))

    # --------------------------------------------------------------- Import / Export

    def _filters(self, *kinds: tuple[str, tuple[str, ...]]) -> Gio.ListStore:
        store = Gio.ListStore.new(Gtk.FileFilter)
        for name, patterns in kinds:
            file_filter = Gtk.FileFilter(name=name)
            for pattern in patterns:
                file_filter.add_pattern(pattern)
            store.append(file_filter)
        return store

    def _open_autoeq(self) -> None:
        self._autoeq_dialog = dialogs.AutoEqDialog(self._model)
        self._autoeq_dialog.connect("closed", lambda _d: setattr(self, "_autoeq_dialog", None))
        self._autoeq_dialog.present(self)

    def _import_file(self) -> None:
        chooser = Gtk.FileDialog(title=_("Profil importieren"), modal=True)
        chooser.set_filters(self._filters((_("EQ-Dateien (Text, JSON)"), ("*.txt", "*.json", "*.TXT", "*.JSON")), (_("Alle Dateien"), ("*",))))

        def done(dialog: Gtk.FileDialog, result) -> None:
            try:
                file = dialog.open_finish(result)
            except GLib.Error:
                return  # abgebrochen
            if file.get_path():
                self._model.import_file(file.get_path())

        chooser.open(self, None, done)

    def _import_clipboard(self) -> None:
        def done(clipboard: Gdk.Clipboard, result) -> None:
            try:
                text = clipboard.read_text_finish(result)
            except GLib.Error:
                text = None
            self._model.import_text(text or "", _("Importiertes Profil"), source=_("Zwischenablage"))

        self.get_clipboard().read_text_async(None, done)

    def _dropped(self, _target, value, _x, _y) -> bool:
        files = value.get_files() if value else []
        if not files or not files[0].get_path():
            return False
        self._model.import_file(files[0].get_path())
        self.show_page("eq")
        return True

    def _show_import_preview(self, pending: PendingImport) -> None:
        if self._autoeq_dialog is not None:
            self._autoeq_dialog.close()
        self._import_dialog = dialogs.import_preview(self, self._model, pending)

    def _save(self, title: str, name: str, content: str) -> None:
        chooser = Gtk.FileDialog(title=title, modal=True, initial_name=name)

        def done(dialog: Gtk.FileDialog, result) -> None:
            try:
                file = dialog.save_finish(result)
            except GLib.Error:
                return
            if file.get_path():
                self._model.write_file(file.get_path(), content)

        chooser.save(self, None, done)

    def _export_profile(self, profile_id: str, kind: str) -> None:
        profile = self._profile(profile_id)
        if profile is None:
            return
        if kind == "txt":
            self._save(_("„{name}“ exportieren").format(name=profile.name), eqio.file_name(profile.name + " ParametricEQ", "txt"),
                       eqio.to_parametric_text(profile))
        else:
            self._save(_("„{name}“ exportieren").format(name=profile.name), eqio.file_name(profile.name, "json"), eqio.to_json([profile]))

    def _export_all(self) -> None:
        profiles = self._model.profiles
        if profiles:
            self._save(_("Alle Profile sichern"), "UTWS Control Profile.json", eqio.to_json(profiles))

    # ------------------------------------------------------------------- Darstellung

    def toast(self, text: str) -> None:
        self._toasts.add_toast(Adw.Toast(title=text, timeout=4))

    def _closing(self, _window) -> bool:
        if not self.is_maximized():
            width, height = self.get_default_size()
            self._model.update_settings(window_width=width, window_height=height, window_maximized=False)
        else:
            self._model.update_settings(window_maximized=True)
        return self.get_application().window_closing(self)

    def refresh(self) -> None:
        model = self._model
        state = model.device
        settings = model.settings
        connected = state.is_connected
        busy = model.is_busy_connecting

        # Karte in der Seitenleiste
        self._card_name.set_label(model.device_name if model.has_device else _("Kein Gerät gewählt"))
        self._card_status.set_label(model.status_text)
        self._card_battery.set_visible(connected)
        self._battery_labels["L"].set_label(fmt.percent(state.battery_left))
        self._battery_labels["R"].set_label(fmt.percent(state.battery_right))

        # Verbindungszeile
        self._dot.set_css_classes(["status-dot"] + (["connected"] if connected else ["connecting"] if busy else []))
        self._link_label.set_label(model.status_text)
        self._link_spinner.set_visible(busy)
        self._link_button.set_label(_("Trennen") if connected else _("Abbrechen") if busy else _("Verbinden"))

        # Banner: genau ein Hinweis, der wichtigste zuerst
        error = model.error_text
        if not model.has_device:
            self._show_banner(_("Wähle deinen UTWS5 aus den Geräten, die mit diesem Rechner gekoppelt sind."), _("Gerät wählen"),
                              lambda: self.activate_action("win.choose-device"))
        elif state.restarting:
            self._show_banner(_("Der Verstärker startet neu. UTWS Control verbindet gleich von selbst wieder."), None, None)
        elif error is not None:
            self._show_banner(error, _("Erneut verbinden"), model.connect)
        elif not connected and not busy:
            self._show_banner(_("Der UTWS5 ist nicht verbunden."), _("Verbinden"), model.connect)
        else:
            self._banner.set_revealed(False)

        editor = model.editor
        writable = connected and not model.eq_locked
        for name in ("refresh", "toggle-eq"):
            self.lookup_action(name).set_enabled(connected)
        self.lookup_action("export-all").set_enabled(bool(model.profiles))
        self.lookup_action("eq-reset").set_enabled(editor.profile is not None and editor.editable)
        self.lookup_action("slot-rename").set_enabled(writable)
        self.lookup_action("slot-save").set_enabled(connected)
        self.lookup_action("setup-names").set_enabled(writable and state.names_scheme != 2)
        for slot in range(gaia.EQ_SLOTS):
            self.lookup_action(f"profile-load-{slot}").set_enabled(writable and state.slots[slot] is not None)

    def _show_banner(self, title: str, button: str | None, action) -> None:
        self._banner_action = action
        self._banner.set_title(title)
        self._banner.set_button_label(button)
        self._banner.set_revealed(True)
