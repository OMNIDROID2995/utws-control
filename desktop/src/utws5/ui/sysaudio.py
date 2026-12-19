"""Bluetooth-Audio dieses Rechners: Codec, dauerhafte Einstellungen und die höhere SBC-XQ-Bitrate
(PipeWire: Neubau im Terminal; PulseAudio: Zeile im Startskript).

Liefert fertige Gruppen für eine `Adw.PreferencesPage`. Alles, was Programme startet, läuft in
einem Hintergrund-Thread; die Ergebnisse kommen über `dispatch` in den GTK-Hauptthread zurück.
"""
from __future__ import annotations

import threading
import time
from dataclasses import replace
from typing import Callable

from gi.repository import Adw, GLib, Gtk

from .. import i18n, sysaudio
from ..i18n import _
from ..sysaudio import AudioStack, CardInfo, FixState, FixStatus, PulseFixState, PulseFixStatus, PulseScript, SettingsFile
from .widgets import Guard

SETTING_KEYS = (sysaudio.KEY_LDAC, sysaudio.KEY_AAC, sysaudio.KEY_SBC_XQ, sysaudio.KEY_RATE)
# So lange wird nach dem Start des Terminals nachgesehen, ob der Fix inzwischen installiert ist.
FIX_POLL_SECONDS = 15
FIX_POLL_ROUNDS = 120


def _khz(rate: int) -> str:
    return (str(rate // 1000) if rate % 1000 == 0 else i18n.decimal(rate / 1000, 1)) + " kHz"


class _Choice:
    """Eine Auswahlzeile, deren Einträge festen Werten zugeordnet sind (None = Voreinstellung)."""

    def __init__(self, title: str, options: list[tuple[object, str]], on_change: Callable[[object], None], guard: Guard) -> None:
        self.values = [value for value, _label in options]
        self.row = Adw.ComboRow(title=title, model=Gtk.StringList.new([label for _value, label in options]))
        self.row.connect("notify::selected", lambda row, _p: None if guard.active else on_change(self.values[row.get_selected()]))

    def show(self, value: object) -> None:
        index = self.values.index(value) if value in self.values else 0
        if self.row.get_selected() != index:
            self.row.set_selected(index)

    def label_of(self, value: object) -> str | None:
        if value not in self.values:
            return None
        return self.row.get_model().get_string(self.values.index(value))


class SystemAudioGroups:
    """`groups` in eine PreferencesPage hängen; `refresh()` liest den Zustand des Rechners neu."""

    def __init__(
        self,
        get_address: Callable[[], str | None],
        window,
        dispatch: Callable[[Callable[[], None]], None],
        settings_file: SettingsFile | None = None,
        pulse_script: PulseScript | None = None,
    ) -> None:
        self._get_address = get_address
        self._window = window
        self._dispatch = dispatch
        self._file = settings_file or SettingsFile()
        self._pulse_script = pulse_script or PulseScript()
        self._guard = Guard()
        self._generation = 0
        self._stack: AudioStack | None = None
        self._card: CardInfo | None = None
        self._fix: FixStatus | None = None
        self._pulse: PulseFixStatus | None = None
        self._manager_started: float | None = None
        self._codec_names: list[str] = []
        self._poll_rounds = 0
        self._poll_source = 0

        self.groups = [self._build_audio(), self._build_fix()]
        self._show()
        self.refresh()

    # ----------------------------------------------------------------------- Aufbau

    def _build_audio(self) -> Adw.PreferencesGroup:
        group = Adw.PreferencesGroup(
            title=_("Codec dieses Rechners einstellen"),
            description=_("Hier wählst du, mit welchem Codec und in welcher Qualität dieser Rechner den Ton an den Verstärker sendet."))

        self._stack_row = Adw.ActionRow(title=_("Audiosystem"), subtitle_selectable=True)
        self._stack_spinner = Adw.Spinner(valign=Gtk.Align.CENTER, visible=False)
        self._stack_row.add_suffix(self._stack_spinner)
        reload_button = Gtk.Button(icon_name="view-refresh-symbolic", valign=Gtk.Align.CENTER, css_classes=["flat"],
                                   tooltip_text=_("Neu lesen"))
        reload_button.connect("clicked", lambda _b: self.refresh())
        self._stack_row.add_suffix(reload_button)
        group.add(self._stack_row)

        self._codec_row = Adw.ComboRow(title=_("Codec zum Verstärker"), model=Gtk.StringList.new([]))
        self._codec_row.connect("notify::selected", self._codec_chosen)
        group.add(self._codec_row)

        self._ldac = _Choice(_("LDAC-Qualität"), [
            (None, _("Voreinstellung des Systems")),
            ("auto", _("Automatisch – passt sich der Verbindung an")),
            ("hq", _("Hoch – 990 kbit/s")),
            ("sq", _("Standard – 660 kbit/s")),
            ("mq", _("Mobil – 330 kbit/s")),
        ], lambda value: self._change(ldac_quality=value), self._guard)
        self._aac = _Choice(_("AAC-Bitrate"), [
            (None, _("Voreinstellung des Systems")),
            (0, _("Konstante Bitrate")),
            *[(level, _("Variable Bitrate, Qualitätsstufe %d") % level) for level in (1, 2, 3, 4, 5)],
        ], lambda value: self._change(aac_bitratemode=value), self._guard)
        self._xq = _Choice(_("SBC-XQ"), [
            (None, _("Voreinstellung des Systems")),
            (True, _("Für alle Geräte einschalten")),
            (False, _("Ausschalten")),
        ], lambda value: self._change(sbc_xq=value), self._guard)
        self._xq.row.set_subtitle(_("Gilt für alle Bluetooth-Geräte an diesem Rechner"))
        self._rate = _Choice(_("Abtastrate"), [
            (None, _("Voreinstellung des Systems")),
            *[(rate, _khz(rate)) for rate in sysaudio.DEFAULT_RATES],
        ], lambda value: self._change(default_rate=value), self._guard)
        self._rate.row.set_subtitle(_("Wunschrate für alle Bluetooth-Geräte; mehr als 48 kHz überträgt nur LDAC"))
        self._setting_rows = [self._ldac.row, self._aac.row, self._xq.row, self._rate.row]
        for row in self._setting_rows:
            group.add(row)

        self._problem_row = Adw.ActionRow(title=_("Dauerhafte Einstellungen nicht möglich"), visible=False)
        self._problem_row.add_prefix(Gtk.Image(icon_name="dialog-information-symbolic"))
        group.add(self._problem_row)

        self._conflict_row = Adw.ActionRow(title=_("Auch in anderen Konfigurationsdateien gesetzt"), visible=False, subtitle_selectable=True)
        self._conflict_row.add_prefix(Gtk.Image(icon_name="dialog-information-symbolic"))
        group.add(self._conflict_row)

        self._apply_row = Adw.ActionRow(
            title=_("Änderungen sind gespeichert, aber noch nicht wirksam"),
            subtitle=_("Sie gelten nach einem Neustart von WirePlumber."), visible=False)
        self._apply_row.add_prefix(Gtk.Image(icon_name="dialog-warning-symbolic", css_classes=["warning"]))
        apply_button = Gtk.Button(label=_("Anwenden …"), valign=Gtk.Align.CENTER, css_classes=["suggested-action"])
        apply_button.connect("clicked", lambda _b: self._confirm_restart())
        self._apply_row.add_suffix(apply_button)
        group.add(self._apply_row)

        self._reset_row = Adw.ButtonRow(title=_("Einstellungen zurücksetzen"), start_icon_name="edit-undo-symbolic", visible=False)
        self._reset_row.connect("activated", lambda _row: self._reset())
        group.add(self._reset_row)
        return group

    def _build_fix(self) -> Adw.PreferencesGroup:
        # Die Beschreibung hängt vom Audiosystem ab und kommt in _show_fix().
        self._fix_group = Adw.PreferencesGroup(title=_("Höhere SBC-XQ-Bitrate"))
        group = self._fix_group
        self._fix_row = Adw.ActionRow(title=_("Status"), subtitle_selectable=True)
        self._fix_icon = Gtk.Image(valign=Gtk.Align.CENTER)
        self._fix_row.add_suffix(self._fix_icon)
        group.add(self._fix_row)

        # PipeWire: Neubau im Terminal.
        self._fix_button = Adw.ButtonRow(title=_("SBC-XQ-Fix im Terminal ausführen …"), start_icon_name="utilities-terminal-symbolic")
        self._fix_button.connect("activated", lambda _row: self._confirm_fix())
        group.add(self._fix_button)

        # PulseAudio: Zeile im Startskript, danach Neustart des Dienstes.
        self._pulse_restart_row = Adw.ActionRow(
            title=_("PulseAudio läuft noch mit dem alten Stand"),
            subtitle=_("Die Änderung gilt nach einem Neustart von PulseAudio."), visible=False)
        self._pulse_restart_row.add_prefix(Gtk.Image(icon_name="dialog-warning-symbolic", css_classes=["warning"]))
        restart_button = Gtk.Button(label=_("Neu starten …"), valign=Gtk.Align.CENTER, css_classes=["suggested-action"])
        restart_button.connect("clicked", lambda _b: self._confirm_pulse_restart())
        self._pulse_restart_row.add_suffix(restart_button)
        group.add(self._pulse_restart_row)
        self._pulse_button = Adw.ButtonRow(visible=False)
        self._pulse_button.connect("activated", lambda _row: self._toggle_pulse())
        group.add(self._pulse_button)
        return group

    # ------------------------------------------------------------------------ Lesen

    def refresh(self) -> None:
        """Liest Audiosystem, Karte und Fix-Zustand neu (im Hintergrund)."""
        self._generation += 1
        generation = self._generation
        address = self._get_address()
        self._stack_spinner.set_visible(True)

        def work() -> None:
            stack = sysaudio.detect_stack()
            card = sysaudio.read_card(address) if address and stack.pulse_interface else None
            pulse = fix = None
            if stack.server == sysaudio.PULSEAUDIO:
                pulse = sysaudio.pulse_fix_status(self._pulse_script)
            else:
                fix = sysaudio.fix_status()
            started = sysaudio.process_start_time("wireplumber")

            def deliver() -> None:
                if generation != self._generation:
                    return
                self._stack, self._card, self._fix, self._pulse, self._manager_started = stack, card, fix, pulse, started
                self._stack_spinner.set_visible(False)
                self._show()

            self._dispatch(deliver)

        threading.Thread(target=work, name="sysaudio-refresh", daemon=True).start()

    def _refresh_fix_only(self) -> None:
        def work() -> None:
            fix = sysaudio.fix_status()

            def deliver() -> None:
                self._fix = fix
                self._show_fix()

            self._dispatch(deliver)

        threading.Thread(target=work, name="sysaudio-fix", daemon=True).start()

    # ------------------------------------------------------------------ Darstellung

    def _stack_text(self, stack: AudioStack) -> str:
        if stack.server is None:
            return _("Kein Audiosystem gefunden (weder PipeWire noch PulseAudio läuft).")
        parts = []
        if stack.server == sysaudio.PIPEWIRE:
            parts.append("PipeWire" + (f" {stack.server_version}" if stack.server_version else ""))
            if stack.session_manager == sysaudio.WIREPLUMBER:
                parts.append("WirePlumber" + (f" {stack.session_manager_version}" if stack.session_manager_version else ""))
            elif stack.session_manager == sysaudio.MEDIA_SESSION:
                parts.append("pipewire-media-session")
            else:
                parts.append(_("kein Sitzungsmanager"))
            parts.append(_("PulseAudio-Schnittstelle (pipewire-pulse)") if stack.pulse_interface else _("ohne PulseAudio-Schnittstelle"))
        else:
            parts.append("PulseAudio" + (f" {stack.server_version}" if stack.server_version else ""))
        return " · ".join(parts)

    def _problem_text(self, problem: str) -> str:
        return {
            "no-audio": _("Ohne laufendes Audiosystem gibt es nichts einzustellen."),
            "pulseaudio": _("PulseAudio kennt diese Einstellungen nicht: LDAC-Qualität, SBC-XQ-Schalter und Abtastrate "
                            "gibt es nur mit PipeWire und WirePlumber."),
            "media-session": _("pipewire-media-session wird nicht mehr gepflegt und hier nicht unterstützt. "
                               "Mit WirePlumber ab 0.5 lassen sich die Einstellungen festlegen."),
            "no-session-manager": _("Es läuft kein Sitzungsmanager. Mit WirePlumber ab 0.5 lassen sich die Einstellungen festlegen."),
            "old-wireplumber": _("Diese WirePlumber-Version nutzt noch das alte Lua-Format. Unterstützt wird WirePlumber ab 0.5."),
        }[problem]

    def _show(self) -> None:
        stack, card = self._stack, self._card
        address = self._get_address()
        with self._guard:
            self._stack_row.set_subtitle(self._stack_text(stack) if stack is not None else _("Wird gelesen …"))

            # Codec der laufenden Verbindung
            names = [codec.name for codec in card.codecs] if card else []
            if names != self._codec_names:
                self._codec_names = names
                self._codec_row.set_model(Gtk.StringList.new([codec.description for codec in card.codecs] if card else []))
            if card and card.active_codec in names:
                self._codec_row.set_selected(names.index(card.active_codec))
            self._codec_row.set_sensitive(bool(card and names and stack and stack.can_switch_codec))
            self._codec_row.set_subtitle(self._codec_subtitle(stack, card, address))

            # Dauerhafte Einstellungen
            problem = stack.settings_problem if stack is not None else None
            usable = stack is not None and problem is None
            settings, _stored_address = self._file.read()
            for row in self._setting_rows:
                row.set_visible(stack is None or usable)
                row.set_sensitive(usable)
            self._ldac.show(settings.ldac_quality)
            self._aac.show(settings.aac_bitratemode)
            self._xq.show(settings.sbc_xq)
            self._rate.show(settings.default_rate)
            for choice, key in ((self._ldac, sysaudio.KEY_LDAC), (self._aac, sysaudio.KEY_AAC)):
                choice.row.set_sensitive(usable and address is not None)
                choice.row.set_subtitle(self._device_subtitle(choice, key, card, address))

            self._problem_row.set_visible(problem is not None)
            if problem is not None:
                self._problem_row.set_subtitle(self._problem_text(problem))

            others = self._file.other_files_setting(SETTING_KEYS, sysaudio.SYSTEM_CONFIG_DIRECTORIES) if usable else {}
            files = sorted({name for names_ in others.values() for name in names_})
            self._conflict_row.set_visible(bool(files))
            if files:
                self._conflict_row.set_subtitle(
                    ", ".join(files) + " – " + _("Was hier gewählt wird, hat Vorrang; „Voreinstellung des Systems“ überlässt es jenen Dateien."))

            pending = usable and self._file.changed_since(self._manager_started)
            self._apply_row.set_visible(bool(pending))
            self._reset_row.set_visible(usable and self._file.exists())
        self._show_fix()

    def _codec_subtitle(self, stack: AudioStack | None, card: CardInfo | None, address: str | None) -> str:
        if stack is None:
            return ""
        if address is None:
            return _("Erst ein Gerät wählen.")
        if not stack.pulse_interface:
            return _("Zum Lesen und Umschalten fehlt die PulseAudio-Schnittstelle (pactl).")
        if card is None:
            return _("Der Verstärker ist an diesem Rechner gerade kein Audiogerät.")
        parts = []
        if not card.is_a2dp and card.profile_description:
            parts.append(card.profile_description)
        described = sysaudio.describe_sample_spec(card.sample_spec)
        if described is not None:
            rate, bits, channels = described
            parts.append(_khz(rate))
            if bits:
                parts.append(_("%d Bit") % bits)
            parts.append(_("Stereo") if channels == 2 else _("Mono") if channels == 1 else _("%d Kanäle") % channels)
        if not card.codecs:
            parts.append(_("Das Audiosystem nennt keine umschaltbaren Codecs."))
        return " · ".join(parts)

    def _device_subtitle(self, choice: _Choice, key: str, card: CardInfo | None, address: str | None) -> str:
        if address is None:
            return _("Erst ein Gerät wählen.")
        effective = card.properties.get(key) if card else None
        if effective is None:
            return _("Gilt für den gewählten Verstärker")
        value: object = effective
        if key == sysaudio.KEY_AAC:
            value = int(effective) if effective.isdigit() else effective
        return _("Gerade wirksam: %s") % (choice.label_of(value) or effective)

    def _show_fix(self) -> None:
        stack = self._stack
        pulse = stack is not None and stack.server == sysaudio.PULSEAUDIO
        self._fix_button.set_visible(not pulse)
        self._pulse_button.set_visible(False)
        self._pulse_restart_row.set_visible(False)
        if stack is None:
            self._fix_group.set_description("")
            self._set_fix_status(_("Wird gelesen …"), None)
            self._fix_button.set_sensitive(False)
        elif stack.server is None:
            self._fix_group.set_description("")
            self._set_fix_status(_("Für dieses System nicht verfügbar: Es läuft weder PipeWire noch PulseAudio."), "unknown")
            self._fix_button.set_sensitive(False)
        elif pulse:
            self._show_pulse_fix()
        else:
            self._show_pipewire_fix()

    def _set_fix_status(self, text: str, kind: str | None) -> None:
        icon, style = {
            "ok": ("object-select-symbolic", "success"),
            "warning": ("dialog-warning-symbolic", "warning"),
            "off": ("window-close-symbolic", "dim-label"),
            "unknown": ("dialog-question-symbolic", "dim-label"),
        }.get(kind, (None, None))
        self._fix_row.set_subtitle(text)
        self._fix_icon.set_visible(icon is not None)
        if icon is not None:
            self._fix_icon.set_from_icon_name(icon)
            self._fix_icon.set_css_classes([style])

    def _bitrates(self) -> dict[str, int]:
        return {
            "old": sysaudio.sbc_bitrate_kbps(43, 44100),
            "new441": sysaudio.sbc_bitrate_kbps(sysaudio.FIX_BITPOOL, 44100),
            "new48": sysaudio.sbc_bitrate_kbps(sysaudio.FIX_BITPOOL, 48000),
        }

    def _show_pipewire_fix(self) -> None:
        self._fix_group.set_description(
            _("PipeWire sendet SBC-XQ mit Bitpool 43 bzw. 39 (rund %(old)d kbit/s). Der Fix hebt ihn auf 53: "
              "%(new441)d kbit/s bei 44,1 kHz, %(new48)d bei 48 kHz. Dafür wird PipeWire aus den Arch-Paketquellen "
              "mit dieser einen Änderung neu gebaut und das Paket mit dem SBC-Codec ersetzt. "
              "Nimmt der Verstärker weniger an, gilt weiter sein Höchstwert.") % self._bitrates())
        status = self._fix
        if status is None:
            self._set_fix_status(_("Wird gelesen …"), None)
            self._fix_button.set_sensitive(False)
            return
        package = f"{status.package} {status.version}" if status.package and status.version else _("installierte Version unbekannt")
        button = _("SBC-XQ-Fix im Terminal ausführen …")
        if status.state is FixState.ACTIVE:
            text = _("Aktiv in %s.") % package
            if status.restart_needed:
                text += " " + _("Die laufenden Audiodienste nutzen noch die alte Bibliothek: einmal ab- und anmelden oder die Dienste neu starten.")
            kind, button = "warning" if status.restart_needed else "ok", _("SBC-XQ-Fix erneut ausführen …")
        elif status.state is FixState.OVERWRITTEN:
            text = _("Nicht mehr aktiv: Ein Update hat ihn überschrieben (angewendet für %(old)s, installiert ist %(new)s). Bitte erneut ausführen.") % {
                "old": status.applied_version or "?", "new": status.version or "?"}
            kind, button = "warning", _("SBC-XQ-Fix erneut ausführen …")
        elif status.state is FixState.INACTIVE:
            text, kind = _("Nicht aktiv. Installiert ist das unveränderte %s.") % package, "off"
        else:
            text, kind = _("Für dieses System nicht verfügbar: Der SBC-Codec von PipeWire ist nicht installiert."), "unknown"
        self._set_fix_status(text, kind)
        self._fix_button.set_title(button)
        self._fix_button.set_sensitive(status.state is not FixState.UNAVAILABLE)

    def _show_pulse_fix(self) -> None:
        status = self._pulse
        if status is None:
            self._fix_group.set_description("")
            self._set_fix_status(_("Wird gelesen …"), None)
            return
        if status.state is PulseFixState.BUILTIN:
            self._fix_group.set_description(
                _("Dieses PulseAudio bringt SBC-XQ in drei festen Stufen mit: 453, 512 und 552 kbit/s. Gewählt wird die Stufe "
                  "oben bei „Codec zum Verstärker“. Ein höherer Bitpool per Konfiguration ist für dieses System nicht verfügbar."))
            card = self._card
            if card is None or card.active_codec is None:
                self._set_fix_status(_("Nicht prüfbar: Der Verstärker ist an diesem Rechner gerade kein Audiogerät."), "unknown")
            elif card.active_codec.startswith("sbc_xq"):
                self._set_fix_status(_("Aktiv: %s.") % card.active_codec_description, "ok")
            else:
                self._set_fix_status(_("Nicht aktiv: Der Verstärker läuft gerade mit %s.") % card.active_codec_description, "off")
            return
        if status.state is PulseFixState.UNAVAILABLE:
            self._fix_group.set_description("")
            self._set_fix_status(
                _("Für dieses System nicht verfügbar: Dieses PulseAudio kennt weder die Einstellung für den Bitpool "
                  "(pulseaudio-modules-bt) noch eigene SBC-XQ-Codecs (ab PulseAudio 15)."), "unknown")
            return

        self._fix_group.set_description(
            _("Dieses PulseAudio nimmt den Bitpool als Einstellung entgegen. Die App trägt dafür einen eigenen Abschnitt in dein "
              "Startskript ein: SBC im Dual-Channel-Modus mit Bitpool 53, das sind %(new441)d kbit/s bei 44,1 kHz und "
              "%(new48)d bei 48 kHz. Gebaut wird nichts; nötig ist nur ein Neustart von PulseAudio.") % self._bitrates())
        script = str(status.script) if status.script else "default.pa"
        if status.state is PulseFixState.ACTIVE:
            if status.configured:
                text, kind = _("Aktiv. Eingetragen in %s.") % script, "ok"
            elif status.restart_needed:
                text, kind = _("Noch aktiv, aber nicht mehr in %s eingetragen. Nach dem Neustart von PulseAudio gilt wieder die Voreinstellung.") % script, "warning"
            else:
                text, kind = _("Aktiv."), "ok"
        elif status.state is PulseFixState.PENDING:
            text, kind = _("Eingetragen in %s, aber noch nicht aktiv: PulseAudio muss neu starten.") % script, "warning"
        else:
            text, kind = _("Nicht aktiv."), "off"
        self._set_fix_status(text, kind)
        self._pulse_restart_row.set_visible(status.restart_needed)
        self._pulse_button.set_visible(True)
        self._pulse_button.set_title(_("Eintrag wieder entfernen") if status.configured else _("Höhere SBC-XQ-Bitrate einrichten"))
        self._pulse_button.set_start_icon_name("edit-undo-symbolic" if status.configured else "document-edit-symbolic")

    # -------------------------------------------------------------------- Bedienung

    def _codec_chosen(self, row: Adw.ComboRow, _param) -> None:
        if self._guard.active or self._card is None:
            return
        index = row.get_selected()
        address = self._get_address()
        if address is None or not 0 <= index < len(self._card.codecs):
            return
        codec = self._card.codecs[index]
        if codec.name == self._card.active_codec:
            return

        def work() -> None:
            ok = sysaudio.switch_codec(address, codec.name)
            time.sleep(1.5)  # das Umschalten baut die Audioverbindung neu auf

            def deliver() -> None:
                if not ok:
                    self._window.toast(_("Der Codec ließ sich nicht umschalten."))
                self.refresh()

            self._dispatch(deliver)

        threading.Thread(target=work, name="sysaudio-codec", daemon=True).start()

    def _change(self, **changes) -> None:
        settings, _stored_address = self._file.read()
        if not self._file.write(replace(settings, **changes), self._get_address()):
            self._window.toast(_("Die Konfigurationsdatei konnte nicht geschrieben werden."))
        self._show()

    def _reset(self) -> None:
        if not self._file.remove():
            self._window.toast(_("Die Konfigurationsdatei konnte nicht entfernt werden."))
        self._show()

    def _confirm_restart(self) -> None:
        dialog = Adw.AlertDialog(
            heading=_("WirePlumber neu starten?"),
            body=_("Damit die Einstellungen gelten, startet der Sitzungsmanager neu. Der Ton setzt dabei für einen Moment aus "
                   "und Bluetooth-Audio verbindet sich neu. Die Steuerverbindung dieser App zum Verstärker bleibt bestehen."))
        dialog.add_response("cancel", _("Abbrechen"))
        dialog.add_response("restart", _("Neu starten"))
        dialog.set_response_appearance("restart", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("restart")
        dialog.set_close_response("cancel")
        dialog.connect("response", lambda _d, response: self._restart() if response == "restart" else None)
        dialog.present(self._window)

    def _restart(self) -> None:
        self._stack_spinner.set_visible(True)

        def work() -> None:
            ok = sysaudio.restart_session_manager()
            time.sleep(2.5)  # bis die Geräte wieder da sind

            def deliver() -> None:
                self._window.toast(_("WirePlumber wurde neu gestartet.") if ok else _("WirePlumber ließ sich nicht neu starten."))
                self.refresh()

            self._dispatch(deliver)

        threading.Thread(target=work, name="sysaudio-restart", daemon=True).start()

    def _refresh_pulse_only(self) -> None:
        def work() -> None:
            status = sysaudio.pulse_fix_status(self._pulse_script)

            def deliver() -> None:
                self._pulse = status
                self._show_fix()

            self._dispatch(deliver)

        threading.Thread(target=work, name="sysaudio-pulse", daemon=True).start()

    def _toggle_pulse(self) -> None:
        status = self._pulse
        if status is None:
            return
        if status.configured:
            if not self._pulse_script.disable():
                self._window.toast(_("Das Startskript konnte nicht geändert werden."))
        elif not self._pulse_script.enable():
            self._window.toast(_("Das Startskript konnte nicht geschrieben werden."))
        self._refresh_pulse_only()

    def _confirm_pulse_restart(self) -> None:
        dialog = Adw.AlertDialog(
            heading=_("PulseAudio neu starten?"),
            body=_("Damit die Änderung gilt, startet PulseAudio neu. Laufende Wiedergabe bricht dabei ab und Bluetooth-Audio "
                   "verbindet sich neu. Die Steuerverbindung dieser App zum Verstärker bleibt bestehen."))
        dialog.add_response("cancel", _("Abbrechen"))
        dialog.add_response("restart", _("Neu starten"))
        dialog.set_response_appearance("restart", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")
        dialog.connect("response", lambda _d, response: self._restart_pulse() if response == "restart" else None)
        dialog.present(self._window)

    def _restart_pulse(self) -> None:
        self._stack_spinner.set_visible(True)

        def work() -> None:
            ok = sysaudio.restart_pulseaudio()
            time.sleep(3.0)  # bis die Geräte wieder da sind

            def deliver() -> None:
                self._window.toast(_("PulseAudio wurde neu gestartet.") if ok else _("PulseAudio ließ sich nicht neu starten."))
                self.refresh()

            self._dispatch(deliver)

        threading.Thread(target=work, name="sysaudio-pulse-restart", daemon=True).start()

    def _confirm_fix(self) -> None:
        status = self._fix
        package = status.package if status and status.package else "pipewire-audio"
        dialog = Adw.AlertDialog(
            heading=_("SBC-XQ-Fix ausführen?"),
            body=_("Es öffnet sich ein Terminal. Das Skript lädt die Arch-Paketquelle der installierten PipeWire-Version, "
                   "setzt den Bitpool von SBC-XQ auf 53, baut PipeWire (einige Minuten, mehrere Gigabyte im Cache-Ordner) und "
                   "ersetzt danach das Systempaket %s. Für fehlende Build-Abhängigkeiten und die Installation fragt es im "
                   "Terminal nach dem sudo-Passwort. Vor dem Start fragt das Skript noch einmal nach.\n\n"
                   "Ein späteres PipeWire-Update überschreibt den Fix; diese Seite zeigt das an.") % package)
        dialog.add_response("cancel", _("Abbrechen"))
        dialog.add_response("run", _("Terminal öffnen"))
        dialog.set_response_appearance("run", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")
        dialog.connect("response", lambda _d, response: self._run_fix() if response == "run" else None)
        dialog.present(self._window)

    def _run_fix(self) -> None:
        if sysaudio.open_fix_terminal(i18n.active):
            self._start_fix_polling()
            return
        command = sysaudio.fix_command_text()
        dialog = Adw.AlertDialog(
            heading=_("Kein Terminal gefunden"),
            body=_("Führe diesen Befehl in einem Terminal aus:"))
        label = Gtk.Label(label=command, selectable=True, wrap=True, wrap_mode=2, xalign=0, css_classes=["monospace"])
        dialog.set_extra_child(label)
        dialog.add_response("close", _("Schließen"))
        dialog.add_response("copy", _("Befehl kopieren"))
        dialog.set_response_appearance("copy", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("copy")
        dialog.set_close_response("close")

        def response(_dialog, name: str) -> None:
            if name == "copy":
                self._window.get_clipboard().set(command)
                self._window.toast(_("Befehl kopiert"))
                self._start_fix_polling()

        dialog.connect("response", response)
        dialog.present(self._window)

    def _start_fix_polling(self) -> None:
        """Solange das Skript laufen könnte, regelmäßig nachsehen, ob der Fix installiert ist."""
        self._poll_rounds = FIX_POLL_ROUNDS
        if self._poll_source:
            return

        def tick() -> bool:
            self._poll_rounds -= 1
            self._refresh_fix_only()
            if self._poll_rounds <= 0:
                self._poll_source = 0
                return False
            return True

        self._poll_source = GLib.timeout_add_seconds(FIX_POLL_SECONDS, tick)
