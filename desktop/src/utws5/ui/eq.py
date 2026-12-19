"""Equalizer: links die Presets im Verstärker und die Bibliothek, rechts Kurve, Bandregler und Bandwerte."""
from __future__ import annotations

from dataclasses import replace

from gi.repository import Adw, Gio, Gtk, Pango

from .. import gaia, peq
from ..i18n import _, ngettext
from ..model import AppModel, preset_name
from ..peq import FilterType
from . import fmt
from .graph import EqGraph
from .widgets import Guard, keep_left_to_right, set_switch


def _vertical_scale(label: str) -> Gtk.Scale:
    scale = Gtk.Scale.new_with_range(Gtk.Orientation.VERTICAL, -peq.GAIN_MAX, peq.GAIN_MAX, 0.1)
    scale.set_inverted(True)
    scale.set_draw_value(False)
    scale.set_round_digits(1)
    scale.set_vexpand(True)
    # Gain hat seinen Nullpunkt in der Mitte; eine von unten gefüllte Spur würde etwas anderes behaupten.
    scale.set_has_origin(False)
    scale.set_size_request(-1, 112)
    scale.set_halign(Gtk.Align.CENTER)
    scale.get_adjustment().set_page_increment(1.0)
    scale.update_property([Gtk.AccessibleProperty.LABEL], [label])
    return scale


def _notice(icon: str, *buttons: Gtk.Widget, classes: tuple[str, ...] = ()) -> tuple[Gtk.Box, Gtk.Label]:
    box = Gtk.Box(spacing=12, css_classes=["notice", *classes])
    box.append(Gtk.Image(icon_name=icon))
    label = Gtk.Label(wrap=True, xalign=0, hexpand=True)
    box.append(label)
    for button in buttons:
        button.set_valign(Gtk.Align.CENTER)
        box.append(button)
    return box, label


class BandColumn(Gtk.Box):
    """Ein Band als Spalte: Nummer, Filtertyp, senkrechter Gain-Regler, Gain und Frequenz."""

    def __init__(self, index: int, on_select, on_gain) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=2, css_classes=["band-column"])
        self.head = Gtk.Button(label=str(index + 1), css_classes=["flat", "band-head"], halign=Gtk.Align.CENTER,
                               tooltip_text=_("Band {number} auswählen").format(number=index + 1))
        self.head.connect("clicked", lambda _b: on_select(index))
        self.kind = Gtk.Label(css_classes=["band-type"])
        self.scale = _vertical_scale(_("Gain Band {number}").format(number=index + 1))
        self.scale.connect("value-changed", lambda s: on_gain(index, round(s.get_value(), 1)))
        self.gain = Gtk.Label(css_classes=["band-gain"])
        self.freq = Gtk.Label(css_classes=["band-freq"])
        for child in (self.head, self.kind, self.scale, self.gain, self.freq):
            self.append(child)


class EqPage(Adw.Bin):
    def __init__(self, model: AppModel, window) -> None:
        super().__init__()
        self._model = model
        self._window = window
        self._guard = Guard()
        self._selected = 0
        self._device_key = None
        self._library_key = None
        self._load_key = None

        self.split = Adw.OverlaySplitView(min_sidebar_width=250, max_sidebar_width=330, sidebar_width_fraction=0.3)
        self.split.set_sidebar(self._build_lists())
        self._stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        self._stack.add_named(self._build_empty(), "empty")
        self._stack.add_named(self._build_editor(), "editor")
        self.split.set_content(self._stack)
        self.split.connect("notify::collapsed", lambda *_: self._sidebar_toggle.set_visible(self.split.get_collapsed()))
        self.set_child(self.split)

        model.subscribe(self.refresh)
        self.refresh()

    # ------------------------------------------------------------------------ Listen

    def _build_lists(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)

        head = Gtk.Box(spacing=6, margin_top=12, margin_bottom=4, margin_start=16, margin_end=10, height_request=34)
        head.append(Gtk.Label(label=_("Im IEM-Verstärker"), xalign=0, hexpand=True, css_classes=["heading"]))
        box.append(head)
        self._device_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["navigation-sidebar", "eq-list"])
        self._device_list.connect("row-activated", lambda _list, row: self._model.select_preset(row.preset))
        box.append(self._device_list)
        self._device_hint = Gtk.Label(xalign=0, wrap=True, css_classes=["dim-label", "caption"],
                                      margin_top=2, margin_bottom=4, margin_start=16, margin_end=12)
        box.append(self._device_hint)

        box.append(Gtk.Separator(margin_top=6))
        head = Gtk.Box(spacing=2, margin_top=8, margin_bottom=4, margin_start=16, margin_end=10)
        head.append(Gtk.Label(label=_("Bibliothek"), xalign=0, hexpand=True, css_classes=["heading"]))
        self._sync_button = Gtk.Button(icon_name="emblem-synchronizing-symbolic", css_classes=["flat"], action_name="win.sync")
        menu = Gio.Menu()
        sources = Gio.Menu()
        sources.append(_("AutoEq-Datenbank durchsuchen …"), "win.import-autoeq")
        sources.append(_("Datei öffnen …"), "win.import-file")
        sources.append(_("Aus Zwischenablage einfügen"), "win.import-clipboard")
        menu.append_section(_("Importieren"), sources)
        backup = Gio.Menu()
        backup.append(_("Alle Profile sichern …"), "win.export-all")
        backup.append(_("Im Netzwerk abgleichen …"), "win.sync")
        menu.append_section(None, backup)
        importer = Gtk.MenuButton(icon_name="folder-download-symbolic", menu_model=menu, css_classes=["flat"],
                                  tooltip_text=_("Importieren und sichern"))
        new = Gtk.Button(icon_name="list-add-symbolic", css_classes=["flat"], tooltip_text=_("Neues Profil (Strg+N)"),
                         action_name="win.new-profile")
        for child in (self._sync_button, importer, new):
            head.append(child)
        box.append(head)

        self._library_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["navigation-sidebar", "eq-list"])
        self._library_list.connect("row-activated", lambda _list, row: self._model.select_profile(row.profile_id))
        box.append(self._library_list)
        self._library_hint = Gtk.Label(xalign=0, wrap=True, css_classes=["dim-label", "caption"],
                                       margin_top=6, margin_bottom=12, margin_start=16, margin_end=12)
        box.append(self._library_hint)
        return Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True, child=box)

    @staticmethod
    def _row(title: str, subtitle: str, active: bool, viewed: bool, menu: Gio.Menu | None, label: str) -> Gtk.ListBoxRow:
        row = Gtk.ListBoxRow()
        if viewed:
            row.add_css_class("viewed")
        box = Gtk.Box(spacing=8, css_classes=["profile-row"])
        box.append(Gtk.Image(icon_name="object-select-symbolic", css_classes=["active-mark"], opacity=1.0 if active else 0.0))
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, valign=Gtk.Align.CENTER)
        name = Gtk.Label(label=title, xalign=0, ellipsize=Pango.EllipsizeMode.END, tooltip_text=title if len(title) > 26 else None)
        if active:
            name.add_css_class("heading")
        text.append(name)
        if subtitle:
            text.append(Gtk.Label(label=subtitle, xalign=0, ellipsize=Pango.EllipsizeMode.END, css_classes=["dim-label", "caption"]))
        box.append(text)
        if menu is not None:
            box.append(Gtk.MenuButton(icon_name="view-more-symbolic", menu_model=menu, css_classes=["flat"], valign=Gtk.Align.CENTER,
                                      tooltip_text=_("Aktionen für „{name}“").format(name=title)))
        row.set_child(box)
        row.update_property([Gtk.AccessibleProperty.LABEL], [label + (" (" + _("aktiv") + ")" if active else "")])
        return row

    def _slot_status(self, slot: int) -> str:
        link = self._model.link_state(slot)
        text = _("Slot {number}").format(number=slot + 1)
        if link == "synced":
            return text + " · " + _("in der Bibliothek")
        if link == "differs":
            return text + " · " + _("weicht vom Profil ab")
        if link == "none":
            return text + " · " + _("nur im Verstärker")
        return text

    def _fill_device_list(self, view) -> None:
        model = self._model
        state = model.device
        connected = state.is_connected
        active = state.eq_preset if connected else None
        slots = [(model.slot_title(slot), self._slot_status(slot)) for slot in range(gaia.EQ_SLOTS)]
        key = (connected, active, view, tuple(slots), state.names_scheme)
        if key == self._device_key:
            return
        self._device_key = key
        self._device_list.remove_all()
        for preset in range(gaia.FIRST_USER_PRESET):
            title = preset_name(preset)
            row = self._row(title, "", preset == active, view == ("preset", preset), None, title)
            row.preset = preset
            self._device_list.append(row)
        for slot, (title, status) in enumerate(slots):
            preset = gaia.FIRST_USER_PRESET + slot
            menu = Gio.Menu()
            menu.append(_("Umbenennen …"), f"win.slot-rename::{slot}")
            menu.append(_("In der Bibliothek sichern"), f"win.slot-save::{slot}")
            if state.names_scheme != 2:
                extra = Gio.Menu()
                extra.append(_("Lange Namen einrichten …"), "win.setup-names")
                menu.append_section(None, extra)
            row = self._row(title, status, preset == active, view == ("preset", preset), menu if connected else None, title)
            row.preset = preset
            self._device_list.append(row)
        self._device_list.set_sensitive(connected)

    def _fill_library_list(self, view) -> None:
        model = self._model
        profiles = model.profiles
        connected = model.device.is_connected
        titles = tuple(model.slot_title(slot) for slot in range(gaia.EQ_SLOTS))
        in_slots = {p.id: tuple(model.slots_of(p.id)) for p in profiles}
        key = (tuple((p.id, p.name, p.source, p.preamp, p.is_flat, in_slots[p.id]) for p in profiles), view, titles, connected)
        if key == self._library_key:
            return
        self._library_key = key
        self._library_list.remove_all()
        for profile in profiles:
            details = [_("Slot {number}").format(number=slot + 1) for slot in in_slots[profile.id]] if connected else []
            if profile.source:
                details.append(profile.source)
            if profile.is_flat:
                details.append(_("Neutral"))
            elif profile.preamp:
                details.append(_("Preamp {gain}").format(gain=fmt.gain(profile.preamp)))
            menu = Gio.Menu()
            load = Gio.Menu()
            for slot, title in enumerate(titles):
                load.append(_("Slot {number} – ersetzt „{name}“").format(number=slot + 1, name=title) if connected
                            else _("Slot {number}").format(number=slot + 1), f"win.profile-load-{slot}::{profile.id}")
            menu.append_section(_("In den Verstärker laden"), load)
            edit = Gio.Menu()
            edit.append(_("Umbenennen …"), f"win.profile-rename::{profile.id}")
            edit.append(_("Duplizieren …"), f"win.profile-duplicate::{profile.id}")
            menu.append_section(None, edit)
            export = Gio.Menu()
            export.append(_("Als Textdatei speichern …"), f"win.profile-export-text::{profile.id}")
            export.append(_("Als Profildatei speichern …"), f"win.profile-export-json::{profile.id}")
            export.append(_("Filterliste kopieren"), f"win.profile-copy-text::{profile.id}")
            menu.append_section(_("Exportieren"), export)
            delete = Gio.Menu()
            delete.append(_("Löschen …"), f"win.profile-delete::{profile.id}")
            menu.append_section(None, delete)
            row = self._row(profile.name, " · ".join(details), False, view == ("profile", profile.id), menu, profile.name)
            row.profile_id = profile.id
            self._library_list.append(row)

    # ------------------------------------------------------------------ Leerzustand

    def _build_empty(self) -> Gtk.Widget:
        page = Adw.StatusPage(
            icon_name="fiio-equalizer-symbolic", title=_("Noch kein Profil"),
            description=_("Lege ein Profil an oder importiere eines. Sobald der UTWS5 verbunden ist, erscheinen hier auch "
                          "seine Presets und die beiden eigenen Slots."))
        buttons = Gtk.Box(spacing=12, halign=Gtk.Align.CENTER)
        buttons.append(Gtk.Button(label=_("Neues Profil"), css_classes=["pill", "suggested-action"], action_name="win.new-profile"))
        buttons.append(Gtk.Button(label=_("AutoEq durchsuchen"), css_classes=["pill"], action_name="win.import-autoeq"))
        page.set_child(buttons)
        return page

    # ----------------------------------------------------------------------- Editor

    def _build_editor(self) -> Gtk.Widget:
        model = self._model
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_top=14, margin_bottom=18, margin_start=18, margin_end=18)

        # Kopf: Name, Status, Laden in den Verstärker, Hauptschalter
        head = Gtk.Box(spacing=12)
        self._sidebar_toggle = Gtk.ToggleButton(icon_name="sidebar-show-symbolic", valign=Gtk.Align.CENTER, visible=False,
                                                tooltip_text=_("Presets und Profile anzeigen"))
        self.split.bind_property("show-sidebar", self._sidebar_toggle, "active", 3)  # bidirektional + sofort abgleichen
        titles = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, valign=Gtk.Align.CENTER)
        self._title = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END, css_classes=["title-2"])
        self._status = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END, css_classes=["dim-label"])
        titles.append(self._title)
        titles.append(self._status)
        self._load = Gtk.MenuButton(label=_("In den Verstärker laden"), valign=Gtk.Align.CENTER)
        self._enabled = Gtk.Switch(valign=Gtk.Align.CENTER)
        self._enabled.update_property([Gtk.AccessibleProperty.LABEL], [_("Equalizer aktiv")])
        self._enabled.connect("notify::active", lambda switch, _p: None if self._guard.active else model.controller.set_eq_enabled(switch.get_active()))
        head.append(self._sidebar_toggle)
        head.append(titles)
        head.append(self._load)
        head.append(Gtk.Label(label=_("Equalizer aktiv"), valign=Gtk.Align.CENTER))
        head.append(self._enabled)
        box.append(head)

        # Hinweis: EQ aus → der Verstärker bleibt unverändert
        unlock = Gtk.Button(label=_("Equalizer einschalten"))
        unlock.connect("clicked", lambda _b: model.controller.set_eq_enabled(True))
        self._lock_notice, label = _notice("changes-prevent-symbolic", unlock, classes=("locked",))
        label.set_label(_("Der Equalizer ist ausgeschaltet. Solange er aus ist, bleibt im Verstärker alles unverändert: kein Presetwechsel, "
                          "keine Werte, kein Laden in einen Slot. Profile anlegen und importieren geht weiterhin."))
        box.append(self._lock_notice)

        # Hinweis: Slot-Inhalt steht in keinem Profil
        save = Gtk.Button(label=_("In der Bibliothek sichern"))
        save.connect("clicked", lambda _b: self._with_slot(model.save_slot_to_library))
        self._unsaved_notice, label = _notice("dialog-information-symbolic", save)
        label.set_label(_("Dieser EQ steht bisher nur im Verstärker. In der Bibliothek gesichert, bleibt er erhalten, "
                          "wenn der Slot überschrieben wird."))
        box.append(self._unsaved_notice)

        # Hinweis: Slot und verknüpftes Profil weichen voneinander ab
        adopt = Gtk.Button(label=_("Vom Verstärker übernehmen"))
        adopt.connect("clicked", lambda _b: self._with_slot(model.adopt_slot))
        push = Gtk.Button(label=_("Profil senden"), css_classes=["suggested-action"])
        push.connect("clicked", lambda _b: self._with_slot(model.push_linked_profile))
        self._differs_notice, self._differs_label = _notice("dialog-warning-symbolic", adopt, push)
        box.append(self._differs_notice)

        # Hinweis: Name im Verstärker gekürzt, weil die langen Namen noch nicht eingerichtet sind
        names = Gtk.Button(label=_("Lange Namen einrichten …"), action_name="win.setup-names")
        self._names_notice, self._names_label = _notice("dialog-information-symbolic", names, classes=("locked",))
        box.append(self._names_notice)

        self._content = Gtk.Stack(vexpand=True)
        self._content.add_named(self._build_curve(), "curve")
        self._stock_page = Adw.StatusPage(icon_name="fiio-equalizer-symbolic", vexpand=True)
        self._content.add_named(self._stock_page, "stock")
        self._wait_page = Adw.StatusPage(vexpand=True)
        self._content.add_named(self._wait_page, "wait")
        box.append(self._content)

        return Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, child=box)

    def _build_curve(self) -> Gtk.Widget:
        model = self._model
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)

        self.graph = EqGraph(on_band_changed=self._band_dragged, on_select=self._select)
        self.graph.set_tooltip_text(_("Punkte ziehen: Frequenz und Gain · Umschalt: nur Gain · Mausrad: Güte"))
        frame = Gtk.Box(css_classes=["eq-frame"], vexpand=True)
        self.graph.set_margin_top(6)
        self.graph.set_margin_bottom(4)
        self.graph.set_margin_start(4)
        self.graph.set_margin_end(4)
        frame.append(self.graph)
        box.append(frame)

        # Bandregler
        strip = Gtk.Box(spacing=4, css_classes=["eq-frame", "band-strip"])
        preamp = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, css_classes=["band-column"], width_request=74)
        preamp.append(Gtk.Label(label=_("Preamp"), css_classes=["heading"], height_request=26))
        preamp.append(Gtk.Label(label=" ", css_classes=["band-type"]))
        self._preamp = _vertical_scale(_("Preamp"))
        self._preamp.connect("value-changed", lambda s: None if self._guard.active else model.set_preamp(round(s.get_value(), 1)))
        self._preamp_value = Gtk.Label(css_classes=["band-gain"])
        self._auto = Gtk.Button(label=_("Auto"), css_classes=["flat", "caption"], halign=Gtk.Align.CENTER,
                                tooltip_text=_("Senkt den Preamp so weit, dass die Kurve nirgends über 0 dB liegt und nichts übersteuert"))
        self._auto.connect("clicked", lambda _b: model.auto_preamp())
        for child in (self._preamp, self._preamp_value, self._auto):
            preamp.append(child)
        strip.append(preamp)
        strip.append(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL, margin_start=4, margin_end=4))
        bands = Gtk.Box(homogeneous=True, hexpand=True, spacing=2)
        self._columns = [BandColumn(i, self._select, self._gain_moved) for i in range(gaia.EQ_BANDS)]
        for column in self._columns:
            bands.append(column)
        strip.append(bands)
        # Die Bänder stehen wie die Frequenzachse der Kurve immer von links (tief) nach rechts (hoch).
        strip.set_direction(Gtk.TextDirection.LTR)
        bands.set_direction(Gtk.TextDirection.LTR)
        self._strip = strip
        # In sehr schmalen Fenstern lassen sich die zehn Spalten seitlich schieben, statt das Fenster aufzudrücken.
        box.append(Gtk.ScrolledWindow(vscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True, child=strip))

        # Werte des gewählten Bandes
        detail = Adw.WrapBox(child_spacing=14, line_spacing=8, css_classes=["eq-frame", "band-detail"])
        self._band_label = Gtk.Label(css_classes=["heading"], width_chars=7, xalign=0)
        self._type = Adw.ToggleGroup(valign=Gtk.Align.CENTER)
        for kind in FilterType:
            self._type.add(Adw.Toggle(name=kind.name, label=fmt.FILTER_NAMES[kind]))
        self._type.connect("notify::active-name", self._type_changed)
        self._freq = Gtk.SpinButton.new_with_range(peq.FREQ_MIN, peq.FREQ_MAX, 1)
        self._freq.get_adjustment().set_page_increment(100)
        self._freq.connect("value-changed", lambda s: self._edit(freq=int(s.get_value())))
        self._gain = Gtk.SpinButton.new_with_range(-peq.GAIN_MAX, peq.GAIN_MAX, 0.1)
        self._gain.set_digits(1)
        self._gain.connect("value-changed", lambda s: self._edit(gain=round(s.get_value(), 1)))
        self._q = Gtk.SpinButton.new_with_range(peq.Q_MIN, peq.Q_MAX, 0.01)
        self._q.set_digits(2)
        self._q.get_adjustment().set_page_increment(0.1)
        self._q.connect("value-changed", lambda s: self._edit(q=round(s.get_value(), 2)))
        for spin in (self._freq, self._gain, self._q):
            spin.set_width_chars(6)
            spin.set_numeric(True)
            keep_left_to_right(spin)

        def field(title: str, widget: Gtk.Widget, unit: str = "") -> Gtk.Box:
            group = Gtk.Box(spacing=8)
            label = Gtk.Label(label=title, css_classes=["dim-label"])
            label.set_mnemonic_widget(widget)
            widget.set_valign(Gtk.Align.CENTER)
            widget.update_property([Gtk.AccessibleProperty.LABEL], [title])
            group.append(label)
            group.append(widget)
            if unit:
                group.append(Gtk.Label(label=unit, css_classes=["dim-label"]))
            return group

        reset_menu = Gio.Menu()
        reset_menu.append(_("Alle Bänder auf 0 dB"), "win.eq-reset")
        self._more = Gtk.MenuButton(icon_name="view-more-symbolic", menu_model=reset_menu, css_classes=["flat"], valign=Gtk.Align.CENTER,
                                    tooltip_text=_("Weitere Aktionen"))
        for child in (self._band_label, self._type, field(_("Frequenz"), self._freq, "Hz"), field(_("Gain"), self._gain, "dB"),
                      field(_("Güte (Q)"), self._q), self._more):
            child.set_valign(Gtk.Align.CENTER)
            detail.append(child)
        self._detail = detail
        box.append(detail)
        return box

    # -------------------------------------------------------------------- Bedienung

    def _with_slot(self, action) -> None:
        slot = self._model.editor.slot
        if slot is not None:
            action(slot)

    def _select(self, index: int) -> None:
        if index != self._selected:
            self._selected = index
            self.refresh()

    def _band_dragged(self, index: int, band) -> None:
        self._selected = index
        self._model.update_band(index, band)

    def _gain_moved(self, index: int, gain: float) -> None:
        if self._guard.active:
            return
        profile = self._model.editor.profile
        if profile is None:
            return
        self._selected = index
        self._model.update_band(index, replace(profile.bands[index], gain=gain))
        self.refresh()

    def _edit(self, **changes) -> None:
        if self._guard.active:
            return
        profile = self._model.editor.profile
        if profile is not None:
            self._model.update_band(self._selected, replace(profile.bands[self._selected], **changes))

    def _type_changed(self, group: Adw.ToggleGroup, _param) -> None:
        name = group.get_active_name()
        if name and not self._guard.active:
            self._edit(type=FilterType[name])

    # ------------------------------------------------------------------- Darstellung

    def _status_text(self, editor, active: bool) -> str:
        model = self._model
        state = model.device
        if editor.kind == "stock":
            text = _("Festes Preset des Verstärkers")
            return text + " · " + _("aktiv") if active else text
        if editor.kind == "slot":
            text = _("Slot {number} im Verstärker").format(number=editor.slot + 1)
            if not state.is_connected:
                return text + " · " + _("nicht verbunden")
            if model.eq_locked:
                return text + " · " + _("Equalizer ist aus, gesperrt")
            if state.pending_writes > 0:
                return text + " · " + _("wird übertragen …")
            if editor.profile is None:
                return text + " · " + _("wird gelesen …")
            return text + " · " + _("Änderungen wirken sofort")
        slots = model.slots_of(editor.profile.id) if editor.profile is not None else []
        if not editor.editable:
            return _("Bibliothek · steckt in Slot {number}, Equalizer ist aus, gesperrt").format(number=slots[0] + 1)
        return _("Bibliothek · Änderungen werden gespeichert")

    def _update_load_menu(self, editor) -> None:
        model = self._model
        connected = model.device.is_connected
        titles = tuple(model.slot_title(slot) for slot in range(gaia.EQ_SLOTS))
        profile_id = editor.profile.id if editor.kind == "profile" and editor.profile is not None else None
        key = (profile_id, titles, connected)
        self._load.set_visible(profile_id is not None)
        if profile_id is None or key == self._load_key:
            return
        self._load_key = key
        menu = Gio.Menu()
        for slot, title in enumerate(titles):
            menu.append(_("Slot {number} – ersetzt „{name}“").format(number=slot + 1, name=title) if connected
                        else _("Slot {number}").format(number=slot + 1), f"win.profile-load-{slot}::{profile_id}")
        self._load.set_menu_model(menu)

    def refresh(self) -> None:
        model = self._model
        state = model.device
        connected = state.is_connected
        locked = model.eq_locked
        view = model.eq_view
        editor = model.editor

        self._fill_device_list(view)
        self._fill_library_list(view)
        if not connected:
            self._device_hint.set_label(_("Nicht verbunden – die Presets des Verstärkers lassen sich erst nach dem Verbinden wählen."))
        elif locked:
            self._device_hint.set_label(_("Der Equalizer ist aus – das aktive Preset lässt sich erst nach dem Einschalten wechseln."))
        else:
            self._device_hint.set_label(_("Anklicken aktiviert das Preset im Verstärker."))

        service = model.sync
        if model.settings.sync_enabled:
            count = sum(1 for peer in service.peers if peer.present and peer.problem is None)
            sync_text = (ngettext("Abgleich mit %d Gerät im Netz", "Abgleich mit %d Geräten im Netz", count) if count
                         else _("Abgleich an – noch kein anderes Gerät gefunden"))
        else:
            sync_text = _("Mit anderen Geräten im Netz abgleichen")
        self._sync_button.set_tooltip_text(sync_text)
        self._sync_button.set_css_classes(["flat", "accent"] if model.settings.sync_enabled else ["flat"])
        if model.profiles:
            hint = ngettext("%d Profil", "%d Profile", len(model.profiles))
            if model.settings.sync_enabled:
                hint += " · " + sync_text
        else:
            hint = _("Noch leer. Profile bleiben auf diesem Rechner und lassen sich in einen der beiden Slots laden.")
        self._library_hint.set_label(hint)

        self._stack.set_visible_child_name("empty" if editor.kind == "none" else "editor")
        if editor.kind == "none":
            return

        active = connected and editor.preset is not None and state.eq_preset == editor.preset
        self._title.set_label(editor.title)
        self._title.set_tooltip_text(editor.title)
        self._status.set_label(self._status_text(editor, active))
        set_switch(self._enabled, state.eq_enabled if connected else None, self._guard)
        self._update_load_menu(editor)
        self._load.set_sensitive(connected and not locked)

        settled = state.pending_writes == 0
        self._lock_notice.set_visible(locked)
        # Ein neutraler Slot enthält nichts, was sich zu sichern lohnt.
        self._unsaved_notice.set_visible(editor.kind == "slot" and editor.link == "none" and settled
                                         and editor.profile is not None and not editor.profile.is_flat)
        self._differs_notice.set_visible(editor.kind == "slot" and editor.link == "differs" and settled and not locked)
        if editor.linked_name:
            self._differs_label.set_label(
                _("Im Slot steht etwas anderes als im Profil „{name}“ der Bibliothek. Übernimm den Stand des Verstärkers ins Profil "
                  "oder sende das Profil erneut.").format(name=editor.linked_name))

        cut = (editor.kind == "slot" and editor.link == "synced" and editor.linked_name != editor.title
               and state.names_scheme != 2 and settled and not locked)
        self._names_notice.set_visible(cut)
        if cut:
            self._names_label.set_label(
                _("Im Verstärker heißt dieser Slot nur „{short}“ – das Profil heißt „{name}“. Von Haus aus fasst ein Slotname acht Zeichen.")
                .format(short=editor.title, name=editor.linked_name))

        if editor.kind == "stock":
            self._content.set_visible_child_name("stock")
            self._stock_page.set_title(editor.title)
            self._stock_page.set_description(
                _("Dieses Preset ist fest im Verstärker hinterlegt. Seine Kurve lässt sich weder auslesen noch ändern. "
                  "Für eigene Kurven gibt es die beiden Slots und die Bibliothek."))
            return
        profile = editor.profile
        if profile is None:
            self._content.set_visible_child_name("wait")
            self._wait_page.set_icon_name("fiio-equalizer-symbolic" if connected else "bluetooth-disconnected-symbolic")
            self._wait_page.set_title(_("Wird gelesen …") if connected else _("Nicht verbunden"))
            self._wait_page.set_description("" if connected else _("Der Inhalt dieses Slots steht im Verstärker. Verbinde den UTWS5, um ihn zu sehen."))
            return
        self._content.set_visible_child_name("curve")

        editable = editor.editable
        selected = min(self._selected, len(profile.bands) - 1)
        self.graph.set_state(profile.bands, profile.preamp, selected, editable)

        with self._guard:
            if round(self._preamp.get_value(), 1) != profile.preamp:
                self._preamp.set_value(profile.preamp)
            self._preamp_value.set_label(fmt.gain(profile.preamp, unit=False))
            for index, (column, band) in enumerate(zip(self._columns, profile.bands)):
                if round(column.scale.get_value(), 1) != band.gain:
                    column.scale.set_value(band.gain)
                column.kind.set_label(fmt.FILTER_SHORT[band.type])
                column.gain.set_label(fmt.gain(band.gain, unit=False))
                column.freq.set_label(fmt.frequency_short(band.freq))
                if index == selected:
                    column.add_css_class("selected")
                else:
                    column.remove_css_class("selected")

            band = profile.bands[selected]
            self._band_label.set_label(_("Band {number}").format(number=selected + 1))
            if self._type.get_active_name() != band.type.name:
                self._type.set_active_name(band.type.name)
            if int(self._freq.get_value()) != band.freq:
                self._freq.set_value(band.freq)
            if round(self._gain.get_value(), 1) != band.gain:
                self._gain.set_value(band.gain)
            if round(self._q.get_value(), 2) != band.q:
                self._q.set_value(band.q)

        for widget in (self._strip, self._detail):
            widget.set_sensitive(editable)
