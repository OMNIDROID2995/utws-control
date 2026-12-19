"""Gerät: Verhalten, Tastenbelegung, Ausschalten, Kopplung, Verbindung, App-Einstellungen und Diagnose."""
from __future__ import annotations

from gi.repository import Adw, Gtk

from .. import autostart, gaia, i18n
from ..i18n import _
from ..model import AppModel
from . import dialogs, fmt
from .widgets import Guard, ScaleRow, set_switch, side_badge


def button_rows(scheme: int | None) -> list[tuple[str, str, str]]:
    """Bedienung der Tasten je Belegung (cc15): Geste, linker Verstärker, rechter Verstärker.

    Nach den Hilfetexten von FiiO und der Kurzanleitung des UTWS5 2025. Die Belegung wird nur
    gelesen – die App schreibt cc15 nie.
    """
    once, twice, thrice, hold = _("1× drücken"), _("2× drücken"), _("3× drücken"), _("2 s halten")
    if scheme == 3:
        rows = [
            (once, _("Wiedergabe starten · Leiser · Anruf annehmen"), _("Wiedergabe starten · Lauter · Anruf annehmen")),
            (twice, _("Sprachassistent · Anruf ablehnen"), _("Pause · Anruf ablehnen")),
            (thrice, _("Ambient ein/aus (inoffiziell, von FiiO nicht dokumentiert)"), "–"),
            (hold, _("Vorheriger Titel · Auflegen"), _("Nächster Titel · Auflegen")),
        ]
    elif scheme == 2:
        rows = [
            (once, _("Wiedergabe fortsetzen · Leiser · Anruf annehmen"), _("Wiedergabe fortsetzen · Lauter · Anruf annehmen")),
            (twice, _("Pause"), _("Pause")),
            (thrice, _("Sprachassistent"), _("Ambient ein/aus")),
            (hold, _("Vorheriger Titel · Auflegen · Anruf ablehnen"), _("Nächster Titel · Auflegen · Anruf ablehnen")),
        ]
    elif scheme == 1:
        rows = [
            (once, _("Wiedergabe/Pause · Anruf annehmen/auflegen"), _("Wiedergabe/Pause · Anruf annehmen/auflegen")),
            (twice, _("Vorheriger Titel · Anruf ablehnen"), _("Nächster Titel · Anruf ablehnen")),
            (thrice, _("Sprachassistent"), _("Sprachassistent")),
            (_("1× drücken, dann halten"), _("Leiser"), _("Lauter")),
        ]
    else:
        rows = []
    rows.append((_("Ausgeschaltet 2 s halten"), _("Einschalten"), _("Einschalten")))
    rows.append((_("5 s halten"), _("Ausschalten"), _("Ausschalten")))
    return rows


class ButtonTable(Gtk.Grid):
    """Tabelle Geste → links / rechts."""

    def __init__(self) -> None:
        super().__init__(column_spacing=16, row_spacing=10, css_classes=["card", "button-table"])
        self._scheme: object = ()

    def show_scheme(self, scheme: int | None) -> None:
        if scheme == self._scheme:
            return
        self._scheme = scheme
        while (child := self.get_first_child()) is not None:
            self.remove(child)
        for column, side in ((1, "L"), (2, "R")):
            head = Gtk.Box(spacing=8)
            head.append(side_badge(side, small=True))
            head.append(Gtk.Label(label=_("Links") if side == "L" else _("Rechts"), xalign=0, css_classes=["heading"]))
            self.attach(head, column, 0, 1, 1)
        for index, (gesture, left, right) in enumerate(button_rows(scheme), start=1):
            self.attach(Gtk.Separator(), 0, index * 2 - 1, 3, 1)
            self.attach(Gtk.Label(label=gesture, xalign=0, yalign=0, wrap=True, max_width_chars=16, css_classes=["heading"]), 0, index * 2, 1, 1)
            for column, text in ((1, left), (2, right)):
                self.attach(Gtk.Label(label=text, xalign=0, yalign=0, wrap=True, hexpand=True, width_chars=12, max_width_chars=30), column, index * 2, 1, 1)


class DevicePage(Adw.Bin):
    def __init__(self, model: AppModel, window) -> None:
        super().__init__()
        self._model = model
        self._window = window
        self._guard = Guard()
        controller = model.controller
        page = Adw.PreferencesPage()

        behavior = Adw.PreferencesGroup(title=_("Verhalten"))
        self._leds = Adw.SwitchRow(title=_("Status-LEDs"))
        self._leds.connect("notify::active", lambda row, _p: None if self._guard.active else controller.set_leds_enabled(row.get_active()))
        self._idle = ScaleRow(_("Automatisch ausschalten"), 0, gaia.IDLE_OFF_MAX_MINUTES, controller.set_idle_off_minutes,
                              format_value=fmt.minutes, marks=(0, 5, 10, 15, 20, 25, 30), page=5)
        behavior.add(self._leds)
        behavior.add(self._idle)
        page.add(behavior)

        self._buttons = Adw.PreferencesGroup(
            title=_("Tastenbelegung"),
            description=_("So sind die Tasten der beiden Verstärker gerade belegt. Die App ändert die Belegung nie."))
        self._scheme_warning = Gtk.Box(spacing=12, css_classes=["notice"], margin_bottom=10)
        self._scheme_warning.append(Gtk.Image(icon_name="dialog-warning-symbolic"))
        self._scheme_warning.append(Gtk.Label(
            label=_("Nur mit der dritten Belegung der FiiO-App („Button function 3“) schaltet der linke Verstärker mit dreimal Drücken "
                    "den Ambient-Modus. Stelle sie in der Original-App von FiiO zurück."),
            wrap=True, xalign=0, hexpand=True))
        self._buttons.add(self._scheme_warning)
        self._table = ButtonTable()
        self._buttons.add(self._table)
        self._buttons.add(Gtk.Label(
            label=_("Belegung nach den Hilfetexten von FiiO (UTWS5) und der Kurzanleitung des UTWS5 2025. Der Dreifachdruck links "
                    "für Ambient ist nicht dokumentiert, funktioniert aber mit dieser Belegung."),
            wrap=True, xalign=0, margin_top=10, css_classes=["dim-label", "caption"]))
        page.add(self._buttons)

        power = Adw.PreferencesGroup(title=_("IEM-Verstärker"))
        self._power_off = Adw.ButtonRow(title=_("Verstärker ausschalten …"), start_icon_name="system-shutdown-symbolic")
        self._power_off.connect("activated", lambda _row: self._confirm_power_off())
        self._reset = Adw.ButtonRow(title=_("Kopplung zurücksetzen …"), start_icon_name="bluetooth-disconnected-symbolic")
        self._reset.add_css_class("destructive-action")
        self._reset.connect("activated", lambda _row: self._confirm_reset())
        power.add(self._power_off)
        power.add(self._reset)
        page.add(power)

        connection = Adw.PreferencesGroup(title=_("Verbindung"))
        self._device = Adw.ActionRow(title=_("Gerät"), subtitle_selectable=True)
        choose = Gtk.Button(label=_("Gerät wählen …"), valign=Gtk.Align.CENTER)
        choose.connect("clicked", lambda _b: window.activate_action("win.choose-device"))
        self._device.add_suffix(choose)
        self._link = Adw.ActionRow(title=_("Steuerkanal"))
        self._link_button = Gtk.Button(valign=Gtk.Align.CENTER)
        self._link_button.connect("clicked", self._toggle_link)
        self._link.add_suffix(self._link_button)
        connection.add(self._device)
        connection.add(self._link)
        page.add(connection)

        app = Adw.PreferencesGroup(title=_("App"))
        languages = i18n.available()
        self._language_codes: list[str | None] = [None, *languages]
        # Die Sprachnamen stehen in ihrer eigenen Sprache, damit man sie auch aus einer fremden heraus findet.
        self._language = Adw.ComboRow(title=_("Sprache"), model=Gtk.StringList.new(
            [_("Systemsprache")] + list(languages.values())))
        self._language.connect("notify::selected", self._language_chosen)
        self._background = Adw.SwitchRow(
            title=_("Beim Schließen im Hintergrund weiterlaufen"),
            subtitle=_("Das Fenster zu schließen beendet die App nicht: Verbindung und Symbol im Benachrichtigungsbereich bleiben. "
                       "Beendet wird über „Beenden“ im Menü oder Strg+Q."))
        self._background.connect("notify::active", self._set_background)
        self._autostart = Adw.SwitchRow(title=_("Beim Anmelden starten"))
        self._autostart.connect("notify::active", self._set_autostart)
        # Solange keine weitere Sprache mitgeliefert ist, gibt es nichts zu wählen.
        self._language.set_visible(len(languages) > 1)
        for row in (self._language, self._background, self._autostart):
            app.add(row)
        page.add(app)

        diagnostics = Adw.PreferencesGroup(title=_("Diagnose"))
        self._refresh_row = Adw.ButtonRow(title=_("Neu vom Gerät lesen"), start_icon_name="view-refresh-symbolic")
        self._refresh_row.connect("activated", lambda _row: model.refresh())
        log = Adw.ActionRow(title=_("Protokoll"), subtitle=_("Gesendete und empfangene GAIA-Frames"), activatable=True)
        log.add_suffix(Gtk.Image(icon_name="go-next-symbolic"))
        log.connect("activated", lambda _row: window.activate_action("win.show-log"))
        diagnostics.add(self._refresh_row)
        diagnostics.add(log)
        page.add(diagnostics)

        self.set_child(page)
        model.subscribe(self.refresh)
        self.refresh()

    # -------------------------------------------------------------------- Bedienung

    def _confirm_power_off(self) -> None:
        dialogs.confirm(
            self._window, _("Verstärker ausschalten?"),
            _("Beide Verstärker schalten sich aus und die Verbindung endet. Zum Einschalten die Taste an jedem Verstärker zwei Sekunden halten."),
            _("Ausschalten"), self._model.power_off, destructive=True)

    def _confirm_reset(self) -> None:
        dialogs.confirm(
            self._window, _("Kopplung zurücksetzen?"),
            _("Der Verstärker löscht seine gesamte Kopplungsliste. Danach kann sich kein Gerät mehr mit ihm verbinden – auch dieser "
              "Rechner und dein Telefon nicht –, bis es neu gekoppelt wurde. Dazu den UTWS5 auf jedem Gerät aus der "
              "Bluetooth-Liste entfernen und neu koppeln."),
            _("Kopplung zurücksetzen"), self._model.reset_pairing, destructive=True,
            acknowledge=_("Mir ist klar, dass danach alle Geräte neu gekoppelt werden müssen."))

    def _toggle_link(self, _button) -> None:
        model = self._model
        if model.device.is_connected or model.is_busy_connecting:
            model.disconnect()
        elif not model.has_device:
            self._window.activate_action("win.choose-device")
        else:
            model.connect()

    def _language_chosen(self, row: Adw.ComboRow, _param) -> None:
        if self._guard.active:
            return
        code = self._language_codes[row.get_selected()]
        if code == self._model.settings.language:
            return
        self._model.update_settings(language=code)
        application = self._window.get_application()
        dialog = Adw.AlertDialog(heading=_("Sprache geändert"),
                                 body=_("Die neue Sprache gilt nach einem Neustart der App. Die Verbindung zum Verstärker wird dabei kurz getrennt."))
        dialog.add_response("later", _("Später"))
        dialog.add_response("restart", _("Jetzt neu starten"))
        dialog.set_response_appearance("restart", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("restart")
        dialog.set_close_response("later")
        dialog.connect("response", lambda _d, response: application.restart() if response == "restart" else None)
        dialog.present(self._window)

    def _set_background(self, row, _param) -> None:
        if self._guard.active:
            return
        enabled = row.get_active()
        self._model.update_settings(keep_running_on_close=enabled)
        if not enabled and autostart.is_enabled():
            # Ohne Hintergrundbetrieb hätte der Start beim Anmelden nichts, was offen bleibt.
            autostart.set_enabled(False)
        self.refresh()

    def _set_autostart(self, row, _param) -> None:
        if self._guard.active:
            return
        enabled = row.get_active()
        if not autostart.set_enabled(enabled):
            self._window.toast(_("Der Autostart-Eintrag konnte nicht geschrieben werden."))
        elif enabled:
            self._model.update_settings(keep_running_on_close=True)
        self.refresh()

    # ------------------------------------------------------------------- Darstellung

    def refresh(self) -> None:
        model = self._model
        state = model.device
        settings = model.settings
        connected = state.is_connected

        set_switch(self._leds, state.leds_enabled if connected else None, self._guard)
        self._idle.set_value(state.idle_off_minutes if connected else None)

        scheme = state.button_scheme if connected else None
        self._buttons.set_visible(scheme is not None)
        if scheme is not None:
            self._table.show_scheme(scheme)
            self._scheme_warning.set_visible(scheme != gaia.REQUIRED_BUTTON_SCHEME)

        self._power_off.set_sensitive(connected)
        self._reset.set_sensitive(connected)

        if settings.device_address:
            self._device.set_title(model.device_name)
            self._device.set_subtitle(settings.device_address)
        else:
            self._device.set_title(_("Kein Gerät gewählt"))
            self._device.set_subtitle("")

        self._link.set_title(model.status_text)
        if connected or model.is_busy_connecting:
            self._link.set_subtitle(_("„Trennen“ gibt den Steuerkanal frei, z. B. für die App auf dem Telefon"))
            self._link_button.set_label(_("Trennen") if connected else _("Abbrechen"))
            self._link_button.set_css_classes([])
        else:
            self._link.set_subtitle("")
            self._link_button.set_label(_("Verbinden"))
            self._link_button.set_css_classes(["suggested-action"])

        with self._guard:
            choice = settings.language if settings.language in self._language_codes else None
            self._language.set_selected(self._language_codes.index(choice))
            self._background.set_active(settings.keep_running_on_close)
            self._autostart.set_active(autostart.is_enabled())
        if choice is None:
            self._language.set_subtitle(i18n.LANGUAGES.get(i18n.system_language(), ""))
        else:
            self._language.set_subtitle("")
        if autostart.has_foreign_entry():
            self._autostart.set_subtitle(_("Es gibt schon einen Autostart-Eintrag, der beim Anmelden das Fenster öffnet. "
                                           "Einschalten ersetzt ihn durch einen Start im Hintergrund."))
        else:
            self._autostart.set_subtitle(_("Startet ohne Fenster im Hintergrund"))
        self._refresh_row.set_sensitive(connected)
