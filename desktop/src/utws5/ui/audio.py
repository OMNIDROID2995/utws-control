"""Audio: Lautstärken und Balance, DAC-Tiefpassfilter, Codecs des Verstärkers, Ansagesprache, Bluetooth-Audio des Rechners."""
from __future__ import annotations

from gi.repository import Adw, GLib, Gtk

from .. import gaia
from ..i18n import _
from ..model import AppModel
from . import dialogs, fmt
from .impulse import ImpulseGraph
from .sysaudio import SystemAudioGroups
from .widgets import Guard, ScaleRow, on_main_thread


def filter_texts() -> tuple[tuple[str, str, str], ...]:
    """Je Filter: Beschreibung, Hinweis zum Codec, Hinweis zur Musik (Datenblatt AK4332 und Recherche)."""
    return (
        (_("Lineare Phase, steile Flanke. Der Frequenzgang bleibt bis 20 kHz gerade und Spiegelfrequenzen werden am stärksten "
           "unterdrückt; dafür schwingt der Impuls vor und nach."),
         _("Passt zu jedem Codec und ist die sichere Wahl für SBC, AAC und aptX (44,1/48 kHz)."),
         _("Alles – nach gängiger Meinung besonders dichte, schnelle, höhenreiche Musik wie Elektronik, Metal und moderner Pop.")),
        (_("Lineare Phase, flache Flanke. Kaum Vor- und Nachschwingen, dafür fallen die obersten Höhen bei 44,1/48 kHz leicht ab "
           "(etwa −3 dB bei 18,5 bis 20 kHz) und Spiegelfrequenzen werden schwächer gedämpft."),
         _("Am sinnvollsten mit 96-kHz-Streams (LDAC mit 990 kbit/s, LHDC, aptX Adaptive): Dort liegt der Abfall oberhalb des Hörbereichs."),
         _("Geschmackssache: helle oder scharf abgemischte Aufnahmen, Stimmen, entspanntes Hören.")),
        (_("Minimalphasig, steile Flanke. Derselbe gerade Frequenzgang wie Sharp, aber ohne Vorschwingen – der Impuls klingt nur nach. "
           "Kürzeste Verzögerung im DAC, bei Bluetooth ohne Belang."),
         _("Gute Wahl für SBC, AAC und aptX (44,1/48 kHz), vor allem bei laut gemasterten Aufnahmen."),
         _("Geschmackssache: impulsreiche Musik – Pop, Rock, Schlagzeug, gezupfte Saiten.")),
        (_("Minimalphasig, flache Flanke. Kürzeste Impulsantwort ohne Vorschwingen; wie bei Slow fallen die obersten Höhen bei "
           "44,1/48 kHz leicht ab und Spiegelfrequenzen bleiben stärker stehen."),
         _("Am besten mit 96-kHz-Streams (LDAC mit 990 kbit/s, LHDC, aptX Adaptive)."),
         _("Geschmackssache: akustische Aufnahmen, Klassik, Jazz – gilt als natürlich und warm.")),
    )


class FilterCard(Gtk.Button):
    """Ein DAC-Filter als Karte: Name, Impulsantwort, Beschreibung, Hinweise zu Codec und Musik."""

    def __init__(self, index: int, texts: tuple[str, str, str], on_choose) -> None:
        super().__init__(css_classes=["card", "filter-card"])
        self._index = index
        description, codec, music = texts
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        head = Gtk.Box(spacing=8)
        head.append(Gtk.Label(label=gaia.DAC_FILTERS[index], xalign=0, hexpand=True, wrap=True, css_classes=["heading"]))
        self._mark = Gtk.Image(icon_name="object-select-symbolic", css_classes=["accent"])
        head.append(self._mark)
        box.append(head)
        self.graph = ImpulseGraph(index)
        box.append(self.graph)
        box.append(Gtk.Label(label=_("Impulsantwort über Abtastwerte"), xalign=1, css_classes=["dim-label", "caption"]))
        box.append(Gtk.Label(label=description, xalign=0, wrap=True, width_chars=24, max_width_chars=44))
        for title, text in ((_("Codec"), codec), (_("Musik"), music)):
            line = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
            line.append(Gtk.Label(label=title, xalign=0, css_classes=["caption-heading", "dim-label"]))
            line.append(Gtk.Label(label=text, xalign=0, wrap=True, width_chars=24, max_width_chars=44, css_classes=["caption"]))
            box.append(line)
        self.set_child(box)
        self.update_property([Gtk.AccessibleProperty.DESCRIPTION], [" ".join(texts)])
        self.connect("clicked", lambda _b: on_choose(index))
        self.set_chosen(False)

    def set_chosen(self, chosen: bool) -> None:
        """Markiert die Karte als den Filter, der im Verstärker eingestellt ist."""
        if chosen:
            self.add_css_class("chosen")
        else:
            self.remove_css_class("chosen")
        self._mark.set_opacity(1.0 if chosen else 0.0)
        self.graph.set_active(chosen)
        name = gaia.DAC_FILTERS[self._index]
        self.update_property([Gtk.AccessibleProperty.LABEL], [name + " (" + _("aktiv") + ")" if chosen else name])


class AudioPage(Adw.Bin):
    def __init__(self, model: AppModel, window) -> None:
        super().__init__()
        self._model = model
        self._window = window
        self._guard = Guard()
        # Noch nicht gesendete Codec-Auswahl; None = zeigt, was im Verstärker steht.
        self._codec_choice: int | None = None
        controller = model.controller
        page = Adw.PreferencesPage()

        volume = Adw.PreferencesGroup(title=_("Lautstärke"))
        self._media = ScaleRow(_("Medienlautstärke"), 0, gaia.VOLUME_MAX, controller.set_media_volume)
        self._call = ScaleRow(_("Anruflautstärke"), 0, gaia.VOLUME_MAX, controller.set_call_volume)
        self._tone = ScaleRow(_("Ansagen und Töne"), 0, gaia.VOLUME_MAX, controller.set_tone_volume)
        self._balance = ScaleRow(_("Balance"), -gaia.BALANCE_MAX, gaia.BALANCE_MAX, controller.set_balance,
                                 format_value=fmt.balance, marks=(-12, -6, 0, 6, 12), page=3, origin=False)
        # Links bleibt links: Die Balance beschreibt die Seiten am Kopf, nicht die Leserichtung.
        self._balance.scale.set_direction(Gtk.TextDirection.LTR)
        for row in (self._media, self._call, self._tone, self._balance):
            volume.add(row)
        page.add(volume)

        self._system = SystemAudioGroups(lambda: model.settings.device_address, window, on_main_thread)
        for group in self._system.groups:
            page.add(group)

        filters = Adw.PreferencesGroup(
            title=_("DAC-Tiefpassfilter"),
            description=_("Das Digitalfilter des Wandlers (AK4332). Es bestimmt, wie der Verstärker das Signal oberhalb des Hörbereichs "
                          "abschneidet. Ein Klick stellt sofort um."))
        flow = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=True, min_children_per_line=1, max_children_per_line=2,
                           column_spacing=12, row_spacing=12, css_classes=["filter-grid"])
        self._filters = [FilterCard(index, texts, controller.set_dac_filter) for index, texts in enumerate(filter_texts())]
        for card in self._filters:
            child = Gtk.FlowBoxChild(focusable=False, child=card)
            flow.append(child)
        filters.add(flow)
        filters.add(Gtk.Label(
            label=_("Die Unterschiede sind klein; FiiO selbst spricht von leichten Anpassungen. Bei SBC, AAC und aptX begrenzt schon der "
                    "Codec die Höhen (etwa 16 bis 19 kHz), bei 96-kHz-Streams verhalten sich alle vier Filter im Hörbereich praktisch "
                    "gleich. Technische Angaben nach dem Datenblatt des AK4332; die Musik-Tipps sind verbreitete Hörgewohnheit, keine "
                    "Messung. Die Kurven sind schematisch."),
            wrap=True, xalign=0, margin_top=10, css_classes=["dim-label", "caption"]))
        self._filter_group = filters
        page.add(filters)

        codecs = Adw.PreferencesGroup(
            title=_("Codecs des IEM-Verstärkers"),
            description=_("Legt fest, welche Bluetooth-Codecs der Verstärker anbietet. SBC ist immer dabei. Welcher Codec benutzt wird, "
                          "handeln Verstärker und Zuspieler beim Verbinden aus."))
        self._active_codec = Adw.ActionRow(title=_("Gerade verwendet"))
        self._active_codec.add_css_class("property")
        codecs.add(self._active_codec)
        self._codec_rows: list[tuple[int, Adw.SwitchRow]] = []
        for bit, name in gaia.CODEC_BITS:
            row = Adw.SwitchRow(title=name)
            row.connect("notify::active", lambda r, _p, bit=bit: self._codec_toggled(bit, r.get_active()))
            self._codec_rows.append((bit, row))
            codecs.add(row)
        self._apply_codecs = Adw.ButtonRow(title=_("Auswahl übernehmen …"))
        self._apply_codecs.add_css_class("suggested-action")
        self._apply_codecs.connect("activated", lambda _row: self._confirm_codecs())
        codecs.add(self._apply_codecs)
        page.add(codecs)

        prompts = Adw.PreferencesGroup(title=_("Ansagen"))
        self._language = Adw.ComboRow(title=_("Sprache der Ansagen"), subtitle=_("Stimme für „Power on“, „Connected“ und Ähnliches"),
                                      model=Gtk.StringList.new([_("Englisch"), _("Chinesisch (Mandarin)")]))
        self._language.connect("notify::selected", self._language_chosen)
        prompts.add(self._language)
        page.add(prompts)

        self.set_child(page)
        self.connect("map", lambda _w: self._system.refresh())
        self._was_connected = model.device.is_connected
        model.subscribe(self.refresh)
        self.refresh()

    def reveal_system_audio(self) -> None:
        """Rollt zu den Codec-Einstellungen dieses Rechners."""
        group = self._system.groups[0]

        def scroll() -> bool:
            view = group.get_ancestor(Gtk.ScrolledWindow)
            content = view.get_child().get_child() if view is not None else None
            if content is not None:
                found, bounds = group.compute_bounds(content)
                if found:
                    view.get_vadjustment().set_value(bounds.get_y() - 12)
            return GLib.SOURCE_REMOVE

        GLib.timeout_add(100, scroll)  # erst nach dem Seitenwechsel steht das Layout

    # -------------------------------------------------------------------- Bedienung

    def _codec_toggled(self, bit: int, active: bool) -> None:
        if self._guard.active:
            return
        enabled = self._model.device.codecs_enabled or 0
        current = self._codec_choice if self._codec_choice is not None else enabled
        choice = current | bit if active else current & ~bit
        self._codec_choice = None if choice == enabled else choice
        self.refresh()

    def _confirm_codecs(self) -> None:
        choice = self._codec_choice
        if choice is None:
            return
        names = [name for bit, name in gaia.CODEC_BITS if choice & bit]
        listing = "SBC" + "".join(", " + name for name in names)

        def apply() -> None:
            self._codec_choice = None
            self._model.apply_codecs(choice)

        dialogs.confirm(
            self._window, _("Codec-Auswahl ändern?"),
            _("Der Verstärker bietet danach an: {codecs}.").format(codecs=listing) + "\n\n"
            + _("Dafür startet er neu. Verbindung und Wiedergabe brechen für etwa 15 Sekunden ab; UTWS Control verbindet "
                "danach von selbst wieder."),
            _("Übernehmen und neu starten"), apply)

    def _language_chosen(self, row: Adw.ComboRow, _param) -> None:
        if not self._guard.active:
            self._model.controller.set_prompt_language(gaia.PROMPT_CHINESE if row.get_selected() == 1 else gaia.PROMPT_ENGLISH)

    # ------------------------------------------------------------------- Darstellung

    def refresh(self) -> None:
        state = self._model.device
        connected = state.is_connected
        if connected != self._was_connected:
            self._was_connected = connected
            self._codec_choice = None
            if self.get_mapped():
                # Mit dem Verstärker ändert sich auch, was das Audiosystem des Rechners über ihn weiß.
                self._system.refresh()

        self._media.set_value(state.media_volume if connected else None)
        self._call.set_value(state.call_volume if connected else None)
        self._tone.set_value(state.tone_volume if connected else None)
        self._balance.set_value(state.balance if connected else None)

        current = state.dac_filter if connected else None
        self._filter_group.set_sensitive(current is not None)
        for index, card in enumerate(self._filters):
            card.set_chosen(index == current)

        supported = state.codecs_supported if connected else None
        enabled = state.codecs_enabled if connected else None
        known = supported is not None and enabled is not None
        shown = self._codec_choice if self._codec_choice is not None and known else enabled
        self._active_codec.set_subtitle(fmt.codec(state.active_codec if connected else None))
        with self._guard:
            for bit, row in self._codec_rows:
                row.set_visible(not known or bool(supported & bit))
                row.set_sensitive(known and not state.restarting)
                row.set_active(bool(shown and shown & bit))
        changed = known and self._codec_choice is not None and self._codec_choice != enabled
        self._apply_codecs.set_visible(changed)

        language = state.prompt_language if connected else None
        self._language.set_sensitive(language is not None)
        with self._guard:
            self._language.set_selected(1 if language == gaia.PROMPT_CHINESE else 0)
