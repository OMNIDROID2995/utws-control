"""Ambient-Modus: ein/aus, Pegel und was nach dem Einschalten des Geräts passieren soll."""
from __future__ import annotations

from gi.repository import Adw

from .. import gaia
from ..i18n import _
from ..model import AppModel
from .widgets import Guard, ScaleRow, set_switch


class AmbientPage(Adw.Bin):
    def __init__(self, model: AppModel) -> None:
        super().__init__()
        self._model = model
        self._guard = Guard()
        page = Adw.PreferencesPage()

        main = Adw.PreferencesGroup(
            description=_("Der Knopf am Gerät (links 3×) kennt nur Stufe {level}. Höhere Stufen gibt es nur hier.").format(
                level=gaia.AMBIENT_BUTTON_LEVEL))
        self._switch = Adw.SwitchRow(title=_("Durchhören"))
        self._switch.connect("notify::active", lambda row, _p: None if self._guard.active else model.controller.set_ambient_enabled(row.get_active()))
        self._level = ScaleRow(
            _("Pegel"), 1, gaia.AMBIENT_MAX, model.controller.set_ambient_level,
            format_value=lambda value: _("Stufe {level}").format(level=value),
            marks=(1, 4, gaia.AMBIENT_BUTTON_LEVEL, 12, gaia.AMBIENT_MAX), page=2)
        main.add(self._switch)
        main.add(self._level)
        page.add(main)

        behavior = Adw.PreferencesGroup(title=_("Verhalten"))
        self._reapply = Adw.SwitchRow(
            title=_("Nach dem Einschalten wiederherstellen"),
            subtitle=_("Der UTWS5 vergisst den Pegel beim Ausschalten. Die App setzt ihn nach jedem Verbinden neu."))
        self._reapply.connect("notify::active", lambda row, _p: None if self._guard.active else model.update_settings(auto_reapply=row.get_active()))
        self._remap = Adw.SwitchRow(
            title=_("Knopf nutzt meinen Pegel"),
            subtitle=_("Schaltet der Knopf Ambient ein, wird statt Stufe {level} dein Pegel gesetzt. "
                       "Dafür muss die App laufen – auch im Hintergrund.").format(level=gaia.AMBIENT_BUTTON_LEVEL))
        self._remap.connect("notify::active", lambda row, _p: None if self._guard.active else model.update_settings(button_remap=row.get_active()))
        self._keep_alive = Adw.SwitchRow(title=_("Sprachoptimiertes Profil halten"))
        self._keep_alive.connect("notify::active", lambda row, _p: None if self._guard.active else model.update_settings(keep_alive=row.get_active()))
        available = model.keep_alive is not None and model.keep_alive.available
        self._keep_alive.set_subtitle(
            _("Hält die Wiedergabekette des Verstärkers aktiv. Das Durchhören klingt dann wie während der Wiedergabe: klar und auf "
              "Sprachverständlichkeit ausgelegt. Ohne diese Option klingt es bei pausierter Wiedergabe dumpfer, aber natürlicher.")
            if available else _("Nicht verfügbar – dafür wird pw-cat (Paket pipewire-audio) oder pacat (Paket libpulse) gebraucht."))
        self._keep_alive_available = available
        behavior.add(self._reapply)
        behavior.add(self._remap)
        behavior.add(self._keep_alive)
        page.add(behavior)

        self.set_child(page)
        model.subscribe(self.refresh)
        self.refresh()

    def refresh(self) -> None:
        model = self._model
        state = model.device
        settings = model.settings
        connected = state.is_connected
        level = state.ambient_level if connected else None

        set_switch(self._switch, (level > 0) if level is not None else None, self._guard)
        if level is None:
            self._switch.set_subtitle("")
        else:
            self._switch.set_subtitle(_("Umgebung wird über die Mikrofone eingespielt") if level > 0 else _("Ausgeschaltet"))
        # Der Regler zeigt den Wunschpegel, auch wenn gerade aus ist; Ziehen schaltet ein.
        shown = level if level else settings.ambient_level
        self._level.set_value(shown if connected else None)

        with self._guard:
            self._reapply.set_active(settings.auto_reapply)
            self._remap.set_active(settings.button_remap)
            self._keep_alive.set_active(settings.keep_alive and self._keep_alive_available)
        self._keep_alive.set_sensitive(self._keep_alive_available)
