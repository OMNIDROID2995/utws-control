"""Die Anwendungslogik hinter der Oberfläche: Verbindung, Presets, Bibliothek, Abgleich, Import und Export.

Kennt kein GTK. Die Oberfläche hängt sich mit `subscribe()` an und liest dann `device`,
`settings`, `profiles` und `editor`; Meldungen kommen über `on_message`.

Der Equalizer hat zwei Seiten: die Presets im Verstärker (sieben feste, dazu die Slots UserEq1 und
UserEq2) und die Bibliothek der App. Ein Slot kann mit einem Bibliotheksprofil verknüpft sein;
solange beide dieselbe Kurve haben, wirkt jede Änderung auf beide.
"""
from __future__ import annotations

import math
import socket
import threading
import time
import uuid
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable

from . import eqio, gaia, names, peq, sync
from .autoeq import AutoEqEntry, AutoEqRepository
from .controller import DeviceState, Utws5Controller
from .eqio import ImportError_, ImportResult
from .gaia import LinkError, RfcommTransport
from .i18n import _, decimal, ngettext
from .peq import PeqBand, PeqProfile
from .store import Dispatch, Library, Observable, Settings, profile_store, run_directly, settings_store

MAX_IMPORT_BYTES = 512 * 1024
DEVICE_FALLBACK_NAME = "FiiO UTWS5"


def error_text_for(reason: LinkError) -> str:
    return {
        LinkError.NO_ADAPTER: _("Dieser Rechner hat kein Bluetooth."),
        LinkError.BLUETOOTH_OFF: _("Bluetooth ist ausgeschaltet."),
        LinkError.NO_DEVICE: _("Es ist noch kein Gerät ausgewählt."),
        LinkError.CONNECT_FAILED: _("Keine Verbindung zum Steuerkanal. Ist der UTWS5 eingeschaltet und mit diesem Rechner verbunden? "
                                    "Der Kanal kann nur von einer App genutzt werden – eine Steuer-App auf dem Telefon muss dort vorher getrennt sein."),
        LinkError.HANDSHAKE_FAILED: _("Das Gerät hat auf die Begrüßung nicht geantwortet."),
        LinkError.NOT_RESPONDING: _("Der Verstärker reagiert nicht auf Befehle. Lege ihn kurz in die Ladeschale und verbinde dann neu."),
        LinkError.LINK_LOST: _("Die Verbindung wurde getrennt."),
    }[reason]


@dataclass(frozen=True)
class PendingImport:
    """Geparster, aber noch nicht übernommener Import – die Vorschau vor dem Speichern."""
    result: ImportResult
    suggested_name: str


@dataclass(frozen=True)
class AutoEqState:
    query: str = ""
    loading: bool = False
    results: tuple[AutoEqEntry, ...] = ()
    failed: bool = False


@dataclass(frozen=True)
class Editor:
    """Was der Equalizer gerade zeigt."""

    # "stock": festes Preset (keine Kurve) · "slot": User-Slot im Verstärker · "profile": Bibliotheksprofil · "none"
    kind: str = "none"
    title: str = ""
    # Die Kurve; None, solange ein Slot noch nicht gelesen ist (oder keine Verbindung besteht).
    profile: PeqProfile | None = None
    editable: bool = False
    preset: int | None = None
    slot: int | None = None
    # Nur bei "slot": "synced", "differs" oder "none" (nicht in der Bibliothek).
    link: str | None = None
    linked_name: str | None = None


def describe_note(note) -> str:
    if isinstance(note, eqio.TooManyFilters):
        return _("Die Datei enthält {total} Filter, das Gerät hat zehn Bänder. Die {dropped} schwächsten wurden weggelassen.").format(
            total=note.total, dropped=note.dropped)
    if isinstance(note, eqio.UnsupportedFilters):
        return _("Nicht unterstützte Filtertypen wurden übersprungen: {types}").format(types=", ".join(note.types))
    if isinstance(note, eqio.Clamped):
        return ngettext("%d Wert lag außerhalb der Gerätegrenzen und wurde begrenzt.",
                        "%d Werte lagen außerhalb der Gerätegrenzen und wurden begrenzt.", note.count)
    if isinstance(note, eqio.FittedFromGraphicEq):
        return _("GraphicEQ-Kurve auf zehn feste Bänder angenähert, größte Abweichung {error} dB. "
                 "Ein ParametricEQ-Export derselben Quelle ist genauer.").format(error=decimal(note.max_error_db))
    return str(note)


def preset_name(index: int) -> str:
    """Anzeigename eines festen Presets (0..6)."""
    name = gaia.STOCK_PRESETS[index]
    return _("Klassik") if name == "Classic" else name


class AppModel(Observable):
    def __init__(
        self,
        config_dir: Path | None,
        cache_dir: Path,
        dispatch: Dispatch = run_directly,
        bluez=None,
        keep_alive=None,
        transport_for: Callable[[Settings], gaia.GaiaTransport] | None = None,
        discovery=None,
    ) -> None:
        super().__init__(dispatch)
        self._dispatch = dispatch
        self.settings_store = settings_store(config_dir / "settings.json" if config_dir else None, dispatch)
        self.profile_store = profile_store(config_dir / "profiles.json" if config_dir else None, dispatch)
        self.controller = Utws5Controller(self.settings_store, transport_for or self._default_transport, dispatch)
        self.autoeq_repository = AutoEqRepository(cache_dir)
        self.bluez = bluez
        self.keep_alive = keep_alive
        self.sync = sync.SyncService(lambda: self.profile_store.value, self.profile_store.update, discovery, dispatch)

        self.on_message: Callable[[str], None] = lambda text: None
        self.on_import_preview: Callable[[PendingImport], None] = lambda pending: None
        self.pending_import: PendingImport | None = None
        self.autoeq = AutoEqState()
        self._search_generation = 0
        self._search_timer: threading.Timer | None = None

        # Bluetooth-Verbindung zum Rechner wird gerade aufgebaut (vor dem Steuerkanal).
        self.bluetooth_connecting = False
        # Nach „Trennen“, Ausschalten oder Kopplungs-Reset nicht von selbst wieder verbinden.
        self._manual_disconnect = False
        self._was_bt_connected = self._bt_connected()
        # Was der Equalizer zeigt: ("preset", 0..8) oder ("profile", id). None = dem Verstärker folgen.
        self._eq_view: tuple[str, object] | None = None
        self._was_connected = False

        self.controller.subscribe(self._on_device_changed)
        self.controller.on_event = self._on_device_event
        self.settings_store.subscribe(self._on_settings_changed)
        self.profile_store.subscribe(self._on_library_changed)
        self.sync.subscribe(self._notify)

    @staticmethod
    def _default_transport(config: Settings) -> gaia.GaiaTransport:
        return RfcommTransport(config.device_address)

    # ----------------------------------------------------------------------- Zustand

    @property
    def device(self) -> DeviceState:
        return self.controller.state

    @property
    def settings(self) -> Settings:
        return self.settings_store.value

    @property
    def library(self) -> Library:
        return self.profile_store.value

    @property
    def profiles(self) -> tuple[PeqProfile, ...]:
        return self.profile_store.value.profiles

    @property
    def device_name(self) -> str:
        return self.device.name or self.settings.device_name or DEVICE_FALLBACK_NAME

    @property
    def has_device(self) -> bool:
        return self.settings.device_address is not None

    @property
    def status_text(self) -> str:
        state = self.device
        if state.is_connected:
            return _("Verbunden")
        if state.restarting:
            return _("Verstärker startet neu …")
        if state.connection.name == "CONNECTING" or self.bluetooth_connecting:
            return _("Verbinde …")
        return _("Nicht verbunden")

    @property
    def is_busy_connecting(self) -> bool:
        return self.bluetooth_connecting or self.device.connection.name == "CONNECTING"

    @property
    def error_text(self) -> str | None:
        """Erklärung, warum gerade keine Verbindung besteht – oder None."""
        state = self.device
        if state.is_connected or self.is_busy_connecting:
            return None
        if self.bluez is not None and self.settings.device_address is not None:
            if not self.bluez.available:
                return error_text_for(LinkError.NO_ADAPTER)
            if not self.bluez.powered:
                return error_text_for(LinkError.BLUETOOTH_OFF)
        if state.error is not None and state.error != LinkError.NO_DEVICE:
            return error_text_for(state.error)
        return None

    def _say(self, text: str) -> None:
        self.on_message(text)

    def _on_settings_changed(self) -> None:
        self._update_keep_alive()
        self._update_sync()
        self._notify()

    def _on_library_changed(self) -> None:
        self.sync.library_changed()
        self._link_slots()
        self._notify()

    def _on_device_changed(self) -> None:
        connected = self.device.is_connected
        if connected != self._was_connected:
            self._was_connected = connected
            # Nach jedem Verbinden zeigt der Equalizer wieder, was im Verstärker aktiv ist.
            self._eq_view = None
        self._link_slots()
        self._update_keep_alive()
        self._notify()

    def _on_device_event(self, event: str, details: dict) -> None:
        if event == "write_mismatch":
            self._say(_("Der Verstärker hat einen Wert nicht übernommen. Die Anzeige zeigt jetzt, was im Verstärker steht."))
        elif event == "codecs":
            if details["ok"]:
                self._say(_("Codec-Auswahl übernommen"))
            elif details["reason"] == "timeout":
                self._say(_("Der Verstärker hat sich nach dem Neustart nicht wieder gemeldet."))
            else:
                self._say(_("Der Verstärker hat die Codec-Auswahl nicht übernommen."))
        elif event == "slot_loaded":
            slot = details["slot"]
            if details["ok"]:
                self._set_link(slot, details["profile_id"])
                self._eq_view = ("preset", gaia.FIRST_USER_PRESET + slot)
                text = _("„{name}“ in Slot {slot} geladen").format(name=details["name"], slot=slot + 1)
                if not details["name_ok"]:
                    text += " – " + _("der Name konnte nicht gespeichert werden")
                self._say(text)
            else:
                self._say(_("Das Laden in den Verstärker ist fehlgeschlagen. Der Slot zeigt, was jetzt im Verstärker steht."))
            self._notify()
        elif event == "renamed":
            if details["ok"]:
                linked = self._synced_profile(details["slot"])
                if linked is not None and linked.name != details["name"]:
                    self._store_profile(replace(linked, name=details["name"]))
            else:
                self._say(_("Der Name konnte nicht im Verstärker gespeichert werden."))
        elif event == "names_ready":
            self._say(_("Lange Preset-Namen sind eingerichtet.") if details["ok"]
                      else _("Der Namensspeicher konnte nicht eingerichtet werden."))
        elif event == "powered_off":
            self._say(_("Der Verstärker wurde ausgeschaltet."))
        elif event == "pairing_reset":
            self._say(_("Kopplung zurückgesetzt. Der Verstärker muss mit allen Geräten neu gekoppelt werden."))
        elif event == "action_failed":
            self._say(_("Der Verstärker hat den Befehl nicht bestätigt."))

    def _update_keep_alive(self) -> None:
        if self.keep_alive is None:
            return
        wanted = self.settings.keep_alive and self.device.is_connected
        self.keep_alive.set_enabled(wanted, self.settings.device_address)

    # -------------------------------------------------------------------- Verbindung

    def _bt_connected(self) -> bool:
        if self.bluez is None:
            return False
        device = self.bluez.find(self.settings.device_address)
        return device is not None and device.connected

    def start(self) -> None:
        """Beim Programmstart: verbinden, wenn das Gerät schon am Rechner hängt."""
        self._update_sync()
        if self.bluez is None:
            if self.has_device:
                self.controller.connect()
        elif self._bt_connected():
            self.controller.connect(retries=2)

    def on_bluetooth_changed(self) -> None:
        """BlueZ meldet eine Änderung: Kommt der UTWS5 dazu, den Steuerkanal gleich mit aufbauen."""
        connected = self._bt_connected()
        appeared = connected and not self._was_bt_connected
        self._was_bt_connected = connected
        if appeared and not self._manual_disconnect and not self.device.is_connected:
            # Direkt nach dem Verbinden ist RFCOMM oft noch nicht bereit: kurz warten, dann mit Wiederholungen.
            timer = threading.Timer(1.0, lambda: self._dispatch(self._connect_after_bluetooth))
            timer.daemon = True
            timer.start()
        self._notify()

    def _connect_after_bluetooth(self) -> None:
        if not self._manual_disconnect and self._bt_connected():
            self.controller.connect(retries=4)

    def connect(self) -> None:
        """„Verbinden“ wurde gedrückt."""
        self._manual_disconnect = False
        config = self.settings
        if config.device_address is None:
            self.controller.connect()  # setzt den Fehler NO_DEVICE
            return
        if self.bluez is None or self._bt_connected():
            self.controller.connect(retries=1)
            return
        # Das Gerät hängt noch nicht an diesem Rechner: erst Bluetooth verbinden (wie in den
        # Einstellungen), danach folgt der Steuerkanal über on_bluetooth_changed().
        self.bluetooth_connecting = True
        self._notify()

        def done(ok: bool) -> None:
            self.bluetooth_connecting = False
            if self._manual_disconnect:
                pass  # inzwischen abgebrochen
            elif not ok:
                self._say(_("Der UTWS5 ist nicht erreichbar. Ist er eingeschaltet und aus der Ladeschale genommen?"))
            elif not self.device.is_connected:
                self._was_bt_connected = True
                self.controller.connect(retries=4)
            self._notify()

        self.bluez.connect_device(config.device_address, done)

    def disconnect(self) -> None:
        self._manual_disconnect = True
        self.bluetooth_connecting = False
        self.controller.disconnect()
        self._notify()

    def refresh(self) -> None:
        self.controller.refresh()

    def paired_devices(self) -> list:
        return self.bluez.devices() if self.bluez is not None else []

    def select_device(self, name: str, address: str) -> None:
        self.controller.disconnect()
        self.settings_store.update(lambda s: replace(s, device_address=address, device_name=name))
        self._was_bt_connected = self._bt_connected()
        self._manual_disconnect = False
        # Nur den Steuerkanal aufbauen, wenn das Gerät schon an diesem Rechner hängt. Es von sich aus
        # herüberzuholen (und damit z. B. vom Telefon wegzuziehen) passiert erst auf „Verbinden“.
        if self.bluez is None or self._bt_connected():
            self.controller.connect(retries=2)
        self._notify()

    def update_settings(self, **changes) -> None:
        self.settings_store.update(lambda s: replace(s, **changes))

    def shutdown(self) -> None:
        # Zuerst speichern: Was danach beim Abbauen hakt, darf keine Einstellungen kosten.
        self.settings_store.flush()
        self.profile_store.flush()
        if self.keep_alive is not None:
            self.keep_alive.set_enabled(False)
        self.sync.stop()
        self.controller.shutdown()
        self.settings_store.flush()
        self.profile_store.flush()

    # ------------------------------------------------------------ Aktionen am Verstärker

    def power_off(self) -> None:
        """Verstärker ausschalten (nach Rückfrage in der Oberfläche)."""
        self._manual_disconnect = True
        self.controller.power_off()

    def reset_pairing(self) -> None:
        """Alle Kopplungen des Verstärkers löschen (nach ausdrücklicher Rückfrage in der Oberfläche)."""
        self._manual_disconnect = True
        self.controller.reset_pairing()

    def apply_codecs(self, mask: int) -> None:
        """Codec-Auswahl schreiben; der Verstärker startet neu und die App verbindet von selbst wieder."""
        self.controller.set_codecs(mask)

    # --------------------------------------------------------------------- Abgleich

    def _update_sync(self) -> None:
        config = self.settings
        wanted = config.sync_enabled and sync.normalize_code(config.sync_code) is not None
        if wanted and not self.sync.running:
            if config.client_id is None:
                config = self.settings_store.update(lambda s: replace(s, client_id=str(uuid.uuid4())))
            self.sync.start(config.sync_code, config.client_id, socket.gethostname() or "Linux")
        elif not wanted and self.sync.running:
            self.sync.stop()

    def set_sync_enabled(self, enabled: bool) -> None:
        """Schaltet den Abgleich; beim ersten Einschalten entsteht ein eigener Code."""
        code = self.settings.sync_code if sync.normalize_code(self.settings.sync_code) else sync.generate_code()
        self.settings_store.update(lambda s: replace(s, sync_enabled=enabled, sync_code=code))

    def set_sync_code(self, code: str) -> bool:
        """Code eines anderen Geräts übernehmen (oder mit None einen neuen erzeugen)."""
        cleaned = sync.normalize_code(code) if code is not None else sync.generate_code()
        if cleaned is None:
            return False
        if self.sync.running:
            self.sync.stop()
        self.settings_store.update(lambda s: replace(s, sync_code=cleaned))
        self._update_sync()
        return True

    def sync_now(self) -> None:
        self.sync.sync_all()

    # ------------------------------------------------------ Presets, Slots, Bibliothek

    @property
    def eq_locked(self) -> bool:
        """Der EQ ist am verbundenen Gerät ausgeschaltet.

        Dann wird nichts EQ-bezogenes gesendet: kein Presetwechsel, keine Wertänderung, kein Laden
        in einen Slot, kein Umbenennen. Anlegen, Importieren und Bearbeiten von Profilen, die in
        keinem Slot stecken, geht weiter. Ohne Verbindung gibt es keine Sperre.
        """
        state = self.device
        return state.is_connected and state.eq_enabled is False

    @staticmethod
    def locked_message() -> str:
        return _("Equalizer ist aus – der Verstärker bleibt unverändert.")

    def linked_profile(self, slot: int) -> PeqProfile | None:
        return self.library.find(self.settings.slot_profile_id(slot))

    def link_state(self, slot: int) -> str | None:
        """"synced", "differs", "none" – oder None, solange der Slot nicht gelesen ist."""
        content = self.device.slots[slot] if self.device.is_connected else None
        if content is None:
            return None
        linked = self.linked_profile(slot)
        if linked is None:
            return "none"
        return "synced" if content.same_curve(linked) else "differs"

    def _synced_profile(self, slot: int) -> PeqProfile | None:
        return self.linked_profile(slot) if self.link_state(slot) == "synced" else None

    def slots_of(self, profile_id: str) -> list[int]:
        """In welchen Slots das Profil laut Verknüpfung steckt."""
        return [slot for slot in range(gaia.EQ_SLOTS) if self.settings.slot_profile_id(slot) == profile_id]

    def _set_link(self, slot: int, profile_id: str | None) -> None:
        self.settings_store.update(lambda s: replace(s, **{f"slot{slot}_profile_id": profile_id}))

    def _link_slots(self) -> None:
        """Slots ohne (gültige) Verknüpfung still mit einem inhaltsgleichen Bibliotheksprofil verbinden.

        Ein neutraler Slot sagt nichts darüber, zu welchem Profil er gehört: Sonst hinge jedes neu
        angelegte (noch neutrale) Profil sofort an einem leeren Slot, und was als Entwurf in der
        Bibliothek gedacht war, ginge beim Bearbeiten in den Verstärker. Ebenso bekommt ein Profil, das
        schon in einem Slot steckt, nicht still einen zweiten dazu.
        """
        state = self.device
        if not state.is_connected:
            return
        for slot in range(gaia.EQ_SLOTS):
            content = state.slots[slot]
            if content is None or self.linked_profile(slot) is not None or content.as_profile().is_flat:
                continue
            same = [p for p in self.profiles if content.same_curve(p) and not self.slots_of(p.id)]
            if same:
                best = next((p for p in same if p.name == content.name), same[0])
                self._set_link(slot, best.id)

    @property
    def eq_view(self) -> tuple[str, object] | None:
        view = self._eq_view
        if view is not None and view[0] == "profile" and self.library.find(view[1]) is None:
            view = None
        if view is None:
            preset = self.device.eq_preset if self.device.is_connected else None
            if preset is not None and 0 <= preset < gaia.NAME_STORE_PRESET:
                return ("preset", preset)
            if self.profiles:
                return ("profile", self.profiles[0].id)
            return ("preset", preset) if preset is not None else None
        return view

    @property
    def editor(self) -> Editor:
        view = self.eq_view
        state = self.device
        connected = state.is_connected
        if view is None:
            return Editor()
        if view[0] == "preset":
            preset = view[1]
            if not 0 <= preset < gaia.NAME_STORE_PRESET:
                return Editor()
            if preset < gaia.FIRST_USER_PRESET:
                return Editor(kind="stock", title=preset_name(preset), preset=preset)
            slot = preset - gaia.FIRST_USER_PRESET
            content = state.slots[slot] if connected else None
            linked = self.linked_profile(slot)
            return Editor(
                kind="slot", preset=preset, slot=slot,
                title=content.name if content is not None else self.slot_title(slot),
                profile=content.as_profile() if content is not None else None,
                editable=content is not None and not self.eq_locked,
                link=self.link_state(slot), linked_name=linked.name if linked is not None else None,
            )
        profile = self.library.find(view[1])
        if profile is None:
            return Editor()
        in_slot = bool(self.slots_of(profile.id))
        return Editor(kind="profile", title=profile.name, profile=profile, editable=not (in_slot and self.eq_locked))

    def slot_title(self, slot: int) -> str:
        """Name des Slots, wie er im Verstärker steht – ohne Verbindung der des verknüpften Profils."""
        content = self.device.slots[slot] if self.device.is_connected else None
        if content is not None:
            return content.name
        linked = self.linked_profile(slot)
        return linked.name if linked is not None else f"UserEq{slot + 1}"

    def select_preset(self, preset: int) -> None:
        """Preset im Verstärker anzeigen und – verbunden, EQ an – aktivieren."""
        if not 0 <= preset < gaia.NAME_STORE_PRESET:
            return
        self._eq_view = ("preset", preset)
        state = self.device
        if state.is_connected and state.eq_preset != preset:
            if self.eq_locked:
                self._say(self.locked_message())
            else:
                self.controller.set_eq_preset(preset)
        self._notify()

    def select_profile(self, profile_id: str) -> None:
        """Bibliotheksprofil anzeigen. Steckt es unverändert in einem Slot, ist der Slot die Ansicht."""
        for slot in self.slots_of(profile_id):
            if self.link_state(slot) == "synced":
                self.select_preset(gaia.FIRST_USER_PRESET + slot)
                return
        self._eq_view = ("profile", profile_id)
        self._notify()

    def _store_profile(self, profile: PeqProfile) -> None:
        """Ersetzt das Profil gleicher ID in der Bibliothek und stempelt die Änderung."""
        def transform(library: Library) -> Library:
            return replace(library, profiles=tuple(
                profile.normalized().touched() if p.id == profile.id and p != profile.normalized() else p for p in library.profiles))
        self.profile_store.update(transform)

    def _edit(self, transform: Callable[[PeqProfile], PeqProfile]) -> PeqProfile | None:
        editor = self.editor
        if editor.profile is None or not editor.editable:
            return None
        new = transform(editor.profile).normalized()
        if editor.kind == "slot":
            linked = self._synced_profile(editor.slot)  # vor dem Schreiben bestimmen
            self.controller.write_curve(editor.slot, new)
            if linked is not None:
                self._store_profile(replace(linked, bands=new.bands, preamp=new.preamp))
        else:
            slots = [slot for slot in self.slots_of(new.id) if self.link_state(slot) == "synced"] if self.controller.eq_writable else []
            self._store_profile(new)
            for slot in slots:
                self.controller.write_curve(slot, new)
        return new

    def update_band(self, index: int, band: PeqBand) -> None:
        normalized = band.normalized()
        self._edit(lambda p: replace(p, bands=p.bands[:index] + (normalized,) + p.bands[index + 1:]))

    def set_preamp(self, db: float) -> None:
        self._edit(lambda p: replace(p, preamp=db))

    def auto_preamp(self) -> None:
        """Preamp so weit absenken, dass die Kurve nirgends über 0 dB liegt (kein Clipping)."""
        profile = self.editor.profile
        if profile is not None:
            self.set_preamp(-math.ceil(max(peq.peak_gain(profile.bands), 0.0) * 10 - 1e-9) / 10)

    def reset_to_flat(self) -> None:
        self._edit(lambda p: replace(p, preamp=0.0, bands=tuple(replace(b, gain=0.0) for b in p.bands)))

    def _add_profiles(self, new: list[PeqProfile]) -> None:
        if not new:
            return
        stamped = tuple(p.normalized().touched() for p in new)
        self.profile_store.update(lambda library: replace(library, profiles=library.profiles + stamped))
        self._eq_view = ("profile", stamped[0].id)
        self._notify()

    def create_profile(self, name: str) -> None:
        self._add_profiles([PeqProfile(name=name)])

    def duplicate_profile(self, profile_id: str, name: str) -> None:
        original = self.library.find(profile_id)
        if original is not None:
            self._add_profiles([replace(original, id=peq.new_id(), name=name, modified=0)])

    def rename_profile(self, profile_id: str, name: str) -> None:
        profile = self.library.find(profile_id)
        if profile is None or not name.strip():
            return
        slots = [slot for slot in self.slots_of(profile_id) if self.link_state(slot) == "synced"] if self.controller.eq_writable else []
        self._store_profile(replace(profile, name=name.strip()))
        for slot in slots:
            self.controller.rename_slot(slot, name)

    def delete_profile(self, profile_id: str) -> None:
        """Löscht aus der Bibliothek. Was in einem Slot des Verstärkers steht, bleibt dort."""
        if self.library.find(profile_id) is None:
            return
        now = int(time.time() * 1000)
        self.profile_store.update(lambda library: Library(
            tuple(p for p in library.profiles if p.id != profile_id),
            tuple(sorted(dict(library.deleted + ((profile_id, now),)).items()))))
        for slot in self.slots_of(profile_id):
            self._set_link(slot, None)
        if self._eq_view == ("profile", profile_id):
            self._eq_view = None
        self._notify()

    def load_profile_to_slot(self, profile_id: str, slot: int) -> None:
        """Schreibt ein Bibliotheksprofil samt Namen in einen Slot des Verstärkers und aktiviert ihn."""
        profile = self.library.find(profile_id)
        if profile is None:
            return
        if not self.device.is_connected:
            self._say(_("Der UTWS5 ist nicht verbunden."))
        elif self.eq_locked:
            self._say(self.locked_message())
        elif self.device.slots[slot] is None:
            self._say(_("Der Equalizer wird noch gelesen. Bitte gleich noch einmal versuchen."))
        else:
            self.controller.load_slot(slot, profile)

    def save_slot_to_library(self, slot: int) -> None:
        """Legt den Inhalt eines Slots als Profil in der Bibliothek ab und verknüpft beide."""
        content = self.device.slots[slot] if self.device.is_connected else None
        if content is None:
            return
        profile = content.as_profile(source=self.device.name).touched()
        self.profile_store.update(lambda library: replace(library, profiles=library.profiles + (profile,)))
        self._set_link(slot, profile.id)
        self._say(_("„{name}“ in der Bibliothek gesichert").format(name=profile.name))

    def adopt_slot(self, slot: int) -> None:
        """Verknüpftes Profil auf den Stand bringen, der im Verstärker steht."""
        content = self.device.slots[slot] if self.device.is_connected else None
        linked = self.linked_profile(slot)
        if content is not None and linked is not None:
            self._store_profile(replace(linked, bands=content.bands, preamp=content.master_gain))

    def push_linked_profile(self, slot: int) -> None:
        """Verknüpftes Profil (wieder) in den Slot schreiben."""
        linked = self.linked_profile(slot)
        if linked is not None:
            self.load_profile_to_slot(linked.id, slot)

    def rename_slot(self, slot: int, name: str) -> None:
        if self.eq_locked:
            self._say(self.locked_message())
        elif names.clean(name):
            self.controller.rename_slot(slot, name)

    def stored_slot_name(self, text: str) -> str:
        """Was nach dem Umbenennen im Verstärker stünde (für die Vorschau beim Tippen)."""
        return names.stored_text(text, self.device.names_scheme == 2)

    def setup_long_names(self) -> None:
        if self.eq_locked:
            self._say(self.locked_message())
        elif not self.controller.setup_long_names():
            self._say(_("Dafür muss der UTWS5 verbunden sein und ein anderes Preset als UserEq3 aktiv sein."))

    # --------------------------------------------------------------- Import / Export

    def import_text(self, text: str, fallback_name: str, source: str | None = None) -> None:
        try:
            pending = PendingImport(eqio.parse(text, fallback_name, source), fallback_name)
        except ImportError_ as e:
            self._say({
                ImportError_.Reason.EMPTY: _("Kein Text zum Einlesen gefunden."),
                ImportError_.Reason.NO_FILTERS: _("Darin wurden keine EQ-Filter erkannt."),
                ImportError_.Reason.BAD_JSON: _("Die JSON-Datei ist kein Profil dieser App."),
            }[e.reason])
            return
        self.pending_import = pending
        self.on_import_preview(pending)

    def import_file(self, path: str) -> None:
        try:
            file = Path(path)
            # EQ-Dateien sind wenige Kilobyte groß; alles darüber ist die falsche Datei.
            if file.stat().st_size > MAX_IMPORT_BYTES:
                raise OSError("zu groß")
            text = file.read_bytes().decode("utf-8", errors="replace")
        except OSError:
            self._say(_("Die Datei konnte nicht gelesen werden."))
            return
        self.import_text(text, eqio.clean_import_name(file.name, _("Importiertes Profil")), source=file.name)

    def confirm_import(self, name: str) -> None:
        pending = self.pending_import
        if pending is None:
            return
        self.pending_import = None
        profiles = list(pending.result.profiles)
        if len(profiles) == 1:
            profiles = [replace(profiles[0], name=name.strip() or pending.suggested_name)]
        # Importierte Profile sind neue Einträge: eigene ID, damit nichts Vorhandenes überschrieben wird.
        existing = {p.id for p in self.profiles}
        profiles = [replace(p, id=peq.new_id()) if p.id in existing else p for p in profiles]
        self._add_profiles(profiles)
        self._say(_("Profil importiert") if len(profiles) == 1 else ngettext("%d Profil importiert", "%d Profile importiert", len(profiles)))

    def cancel_import(self) -> None:
        self.pending_import = None

    def search_autoeq(self, query: str) -> None:
        self._search_generation += 1
        generation = self._search_generation
        if self._search_timer is not None:
            self._search_timer.cancel()
        if len(query.strip()) < 2:
            self.autoeq = AutoEqState(query=query)
            self._notify()
            return
        self.autoeq = replace(self.autoeq, query=query, loading=True, failed=False)
        self._notify()

        def work() -> None:
            try:
                results, failed = tuple(self.autoeq_repository.search(query)), False
            except OSError:
                results, failed = (), True

            def deliver() -> None:
                if generation == self._search_generation:
                    self.autoeq = AutoEqState(query=query, results=results, failed=failed)
                    self._notify()

            self._dispatch(deliver)

        # Kurz warten, damit nicht jeder Tastendruck eine Suche startet.
        self._search_timer = threading.Timer(0.25, work)
        self._search_timer.daemon = True
        self._search_timer.start()

    def import_autoeq(self, entry: AutoEqEntry) -> None:
        self.autoeq = replace(self.autoeq, loading=True)
        self._notify()

        def work() -> None:
            try:
                text = self.autoeq_repository.download(entry)
            except OSError:
                text = None

            def deliver() -> None:
                self.autoeq = replace(self.autoeq, loading=False)
                self._notify()
                if text is None:
                    self._say(_("Das Profil konnte nicht geladen werden."))
                else:
                    self.import_text(text, entry.profile_name, source=f"AutoEq · {entry.source}")

            self._dispatch(deliver)

        threading.Thread(target=work, daemon=True).start()

    def write_file(self, path: str, content: str) -> None:
        try:
            Path(path).write_text(content, encoding="utf-8")
            self._say(_("Gespeichert"))
        except OSError:
            self._say(_("Die Datei konnte nicht geschrieben werden."))
