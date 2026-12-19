"""Presets im Verstärker, Bibliothek, Verknüpfung und EQ-Sperre auf Ebene der Anwendungslogik."""
import json
import time
from dataclasses import replace

import pytest

from utws5 import eqio, gaia, peq
from utws5.fake import FakeMemory, FakeUtws5
from utws5.gaia import LinkError
from utws5.model import AppModel
from utws5.peq import FilterType, PeqBand
from utws5.store import Settings

ADDRESS = "00:11:22:33:44:55"
EQ_WRITES = (0xCC18, 0xCC2B, 0xCC1A, 0xCC30)
LONG_NAME = "Audio-Technica ATH-ADX5000 (Yaxi A2000Z,AD2000X earpads) - GRAS 43AG-7 over-ear"
LOCKED = "Equalizer ist aus – der Verstärker bleibt unverändert."


def until(condition, timeout=5.0):
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError("Bedingung nicht erreicht")
        time.sleep(0.01)


class Rig:
    def __init__(self, tmp_path) -> None:
        self.config = tmp_path / "config"
        self.cache = tmp_path / "cache"
        self.memory = FakeMemory()
        self.messages: list[str] = []
        self.model = self.open()

    def open(self) -> AppModel:
        model = AppModel(self.config, self.cache, transport_for=lambda config: FakeUtws5(self.memory))
        model.controller.RETRY_DELAY_S = 0.1
        model.on_message = self.messages.append
        return model

    def connect(self) -> AppModel:
        model = self.model
        if model.has_device:
            model.connect()
        else:
            model.select_device("FIIO UTWS5", ADDRESS)
        until(lambda: model.device.is_connected)
        until(lambda: model.device.slots[1] is not None)
        return model

    def idle(self) -> None:
        until(lambda: self.model.device.pending_writes == 0)

    def said(self, text: str) -> None:
        until(lambda: any(text in message for message in self.messages))

    def eq_writes(self) -> tuple[int, ...]:
        return tuple(self.memory.sent(command) for command in EQ_WRITES)

    def lock(self) -> None:
        self.model.controller.set_eq_enabled(False)
        until(lambda: self.memory.bytes[gaia.GET_EQ_ENABLED] == 0)
        self.idle()
        assert self.model.eq_locked


@pytest.fixture
def rig(tmp_path):
    rig = Rig(tmp_path)
    yield rig
    rig.model.shutdown()


def test_first_contact_shows_the_active_slot_and_writes_nothing(rig):
    model = rig.connect()
    assert model.profiles == ()  # die Bibliothek füllt sich nicht von selbst
    assert model.eq_view == ("preset", 8)
    editor = model.editor
    assert (editor.kind, editor.slot, editor.title, editor.link, editor.editable) == ("slot", 1, "UserEq2", "none", True)
    assert editor.profile.bands == peq.default_bands()
    time.sleep(0.3)
    writes = {gaia.SET_DAC_FILTER, gaia.SET_BALANCE, gaia.SET_MEDIA_VOLUME, gaia.SET_TONE_VOLUME, gaia.SET_CALL_VOLUME,
              gaia.SET_IDLE_OFF, gaia.SET_EQ_ENABLED, gaia.SET_EQ_BAND, gaia.SET_EQ_PRESET, gaia.SET_PROMPT_LANGUAGE, gaia.SET_LEDS,
              gaia.SET_AMBIENT, gaia.SET_CODECS, gaia.SET_EQ_MASTER_GAIN, gaia.SET_EQ_PRESET_NAME, gaia.SHUTDOWN, gaia.RESET_PAIRING}
    assert not [frame for frame in rig.memory.received if frame.vendor == gaia.VENDOR_FIIO and frame.command & 0xFF in writes]
    assert rig.messages == []


def test_editing_the_active_slot_goes_to_the_device_only(rig):
    model = rig.connect()
    model.update_band(3, replace(model.editor.profile.bands[3], gain=4.54))
    until(lambda: rig.memory.bands[1][3][0] == 45)
    assert model.editor.profile.bands[3].gain == 4.5  # auf Geräteauflösung gerundet
    assert model.profiles == () and model.editor.link == "none"


def test_saving_a_slot_links_it_and_edits_write_through_both_ways(rig):
    model = rig.connect()
    model.update_band(3, replace(model.editor.profile.bands[3], gain=4.5))
    model.save_slot_to_library(1)
    assert rig.messages[-1] == "„UserEq2“ in der Bibliothek gesichert"
    profile = model.profiles[0]
    assert (profile.name, profile.source, profile.bands[3].gain) == ("UserEq2", "FIIO UTWS5", 4.5)
    assert profile.modified > 0
    assert model.settings.slot1_profile_id == profile.id and model.editor.link == "synced"
    assert model.slots_of(profile.id) == [1]

    # Bearbeiten im Slot ändert das verknüpfte Profil mit …
    stamp = profile.modified
    model.set_preamp(-3.0)
    until(lambda: rig.memory.master[1] == -3.0)
    assert model.linked_profile(1).preamp == -3.0 and model.linked_profile(1).modified > stamp
    # … und wer das Profil in der Bibliothek anklickt, landet im Slot.
    model.select_profile(profile.id)
    assert model.eq_view == ("preset", 8) and model.editor.kind == "slot"
    model.update_band(0, PeqBand(FilterType.LOW_SHELF, 105, 3.3, 0.7))
    until(lambda: rig.memory.bands[1][0] == (33, 105, 70, 1))
    assert model.linked_profile(1).bands[0] == PeqBand(FilterType.LOW_SHELF, 105, 3.3, 0.7)
    rig.idle()
    until(lambda: model.link_state(1) == "synced")

    # „Auto“ senkt den Preamp so weit, dass die Kurve nirgends über 0 dB liegt – und nicht weiter als nötig.
    model.auto_preamp()
    peak = peq.peak_gain(model.editor.profile.bands)
    until(lambda: rig.memory.master[1] != -3.0)
    assert peak >= 4.5 and 0 <= -rig.memory.master[1] - peak < 0.1
    assert model.linked_profile(1).preamp == rig.memory.master[1]
    model.reset_to_flat()
    until(lambda: rig.memory.bands[1][3][0] == 0 and rig.memory.master[1] == 0.0)
    assert model.linked_profile(1).is_flat


def test_library_and_links_survive_a_restart(rig):
    model = rig.connect()
    model.update_band(2, PeqBand(freq=125, gain=4.0, q=1.0))
    model.save_slot_to_library(1)
    profile_id = model.profiles[0].id
    until(lambda: rig.memory.bands[1][2] == (40, 125, 100, 0))
    model.shutdown()

    stored = json.loads((rig.config / "profiles.json").read_text())
    assert [p["name"] for p in stored["profiles"]] == ["UserEq2"] and stored["deleted"] == {}
    rig.model = again = rig.open()
    assert again.profiles[0].bands[2].gain == 4.0
    assert again.settings.slot1_profile_id == profile_id and again.settings.device_address == ADDRESS
    # Ohne Verbindung gibt es keine Sperre und der Slot trägt den Namen des verknüpften Profils.
    assert not again.eq_locked and again.slot_title(1) == "UserEq2" and again.slot_title(0) == "UserEq1"
    rig.connect()
    assert again.link_state(1) == "synced"


def test_settings_of_version_0_1_keep_the_active_profile_as_slot_2():
    old = Settings.from_dict({"device_address": ADDRESS, "active_profile_id": "abc", "demo_mode": True, "keep_alive": True})
    assert old.slot1_profile_id == "abc" and old.slot0_profile_id is None
    assert old.device_address == ADDRESS and old.keep_alive is True
    assert not hasattr(old, "demo_mode")


def test_a_slot_changed_elsewhere_is_reported_and_can_go_either_way(rig):
    model = rig.connect()
    model.save_slot_to_library(1)
    profile_id = model.profiles[0].id
    # Eine andere App (oder das Telefon) hat den Slot inzwischen verändert.
    rig.memory.bands[1][4] = (-30, 500, 141, 0)
    model.refresh()
    until(lambda: model.link_state(1) == "differs")
    assert model.editor.link == "differs" and model.editor.linked_name == "UserEq2"
    assert model.library.find(profile_id).bands[4].gain == 0.0  # nichts wurde still überschrieben
    # Ein abweichendes Profil ist eine eigene Ansicht und schreibt beim Bearbeiten nicht in den Slot.
    model.select_profile(profile_id)
    assert model.eq_view == ("profile", profile_id)
    count = rig.memory.sent(0xCC18)
    model.update_band(9, replace(model.editor.profile.bands[9], gain=-1.0))
    time.sleep(0.3)
    assert rig.memory.sent(0xCC18) == count

    # Richtung 1: das Profil senden.
    model.push_linked_profile(1)
    rig.said("in Slot 2 geladen")
    assert rig.memory.bands[1][4][0] == 0 and rig.memory.bands[1][9][0] == -10
    assert model.link_state(1) == "synced"

    # Richtung 2: den Stand des Verstärkers übernehmen.
    rig.memory.bands[1][4] = (20, 500, 141, 0)
    model.refresh()
    until(lambda: model.link_state(1) == "differs")
    model.adopt_slot(1)
    assert model.library.find(profile_id).bands[4].gain == 2.0 and model.link_state(1) == "synced"


def test_a_slot_with_the_same_curve_as_a_profile_is_linked_silently(rig):
    model = rig.model
    model.import_text("Preamp: -2 dB\nFilter 1: ON PK Fc 100 Hz Gain 3 dB Q 1", "Import")
    model.confirm_import("Mein Import")
    profile = model.profiles[0]
    for index, band in enumerate(profile.bands):
        rig.memory.bands[0][index] = peq.decode_raw_band(peq.encode_band(0, index, band))
    rig.memory.master[0] = profile.preamp
    rig.connect()
    until(lambda: model.settings.slot0_profile_id == profile.id)
    assert model.link_state(0) == "synced" and model.link_state(1) == "none"
    assert rig.eq_writes() == (0, 0, 0, 0)


def test_a_new_profile_is_a_draft_and_never_attached_to_an_empty_slot(rig):
    """Beide Slots sind ab Werk neutral – wie jedes neu angelegte Profil. Gleichheit heißt da nichts."""
    model = rig.connect()
    model.create_profile("Entwurf")
    draft = model.eq_view[1]
    assert model.slots_of(draft) == [] and model.link_state(0) == "none" and model.link_state(1) == "none"
    assert model.editor.kind == "profile"
    model.update_band(0, PeqBand(gain=5.0))
    model.set_preamp(-5.0)
    time.sleep(0.4)
    assert rig.eq_writes() == (0, 0, 0, 0)
    # Auch bei ausgeschaltetem EQ bleibt der Entwurf bearbeitbar.
    rig.lock()
    model.create_profile("Zweiter Entwurf")
    assert model.editor.editable
    model.update_band(1, PeqBand(gain=-2.0))
    assert model.profiles[1].bands[1].gain == -2.0

    # Ein Profil, das schon in einem Slot steckt, bekommt nicht still den zweiten dazu.
    model.controller.set_eq_enabled(True)
    until(lambda: not model.eq_locked)
    model.load_profile_to_slot(draft, 0)
    rig.said("in Slot 1 geladen")
    for index, values in enumerate(rig.memory.bands[0]):
        rig.memory.bands[1][index] = values
    rig.memory.master[1] = rig.memory.master[0]
    model.refresh()
    until(lambda: model.device.slots[1] is not None and model.device.slots[1].master_gain == -5.0)
    rig.idle()
    assert model.slots_of(draft) == [0] and model.link_state(1) == "none"


def test_loading_a_profile_into_a_slot_writes_name_and_curve_and_activates_it(rig):
    model = rig.connect()
    model.setup_long_names()
    rig.said("Lange Preset-Namen sind eingerichtet.")
    assert model.device.names_scheme == 2

    model.create_profile("Truthear Hexa - 711 in-ear")
    profile_id = model.eq_view[1]
    assert model.editor.kind == "profile" and model.editor.editable
    model.update_band(0, PeqBand(FilterType.LOW_SHELF, 105, -2.0, 0.7))
    model.set_preamp(-1.5)
    time.sleep(0.3)
    assert rig.eq_writes()[:2] == (10, 0)  # nur die zehn leeren Bänder des Namensspeichers, nichts vom Profil

    model.load_profile_to_slot(profile_id, 0)
    rig.said("„Truthear Hexa - 711 in-ear“ in Slot 1 geladen")
    assert rig.memory.names[0] == bytes.fromhex("7f0c5284")
    assert rig.memory.bands[0][0] == (-20, 105, 70, 1) and rig.memory.master[0] == -1.5
    assert rig.memory.bytes[gaia.GET_EQ_PRESET] == 7 and model.device.eq_preset == 7
    assert model.settings.slot0_profile_id == profile_id and model.link_state(0) == "synced"
    assert model.eq_view == ("preset", 7) and model.editor.title == "Truthear Hexa - 711 in-ear"

    # Umbenennen des Slots benennt das verknüpfte Profil mit um – und umgekehrt.
    model.rename_slot(0, LONG_NAME)
    until(lambda: model.library.find(profile_id).name == LONG_NAME)
    assert model.device.slots[0].name == LONG_NAME and rig.memory.names[0] == bytes.fromhex("7fcffca418ce2041")
    assert rig.memory.bands[2][:5] == [(-41, 2019, 142, 1), (-86, 12569, 64, 1), (-77, 3781, 183, 1), (0, 15892, 25, 0), (0, 20, 25, 0)]
    model.rename_profile(profile_id, "Hexa")
    until(lambda: model.device.slots[0].name == "Hexa" and rig.memory.names[0] == b"Hexa")
    assert b"\x09" not in rig.memory.payloads(0xCC1A)


def test_the_preview_tells_what_the_device_will_store(rig):
    model = rig.connect()
    assert model.stored_slot_name("Truthear Hexa") == "Truthear"  # ohne Namensspeicher: acht Byte
    assert model.stored_slot_name("  Hexa  ") == "Hexa"
    model.setup_long_names()
    until(lambda: model.device.names_scheme == 2)
    assert model.stored_slot_name("Truthear Hexa") == "Truthear Hexa"
    assert model.stored_slot_name("Mein eigenes Preset 2027 - Bässe +3 für lange Fahrten") == "Mein eigenes Preset 2027"


def test_locked_equalizer_leaves_the_device_alone_but_the_library_usable(rig):
    model = rig.connect()
    model.save_slot_to_library(1)
    linked = model.profiles[0]
    model.create_profile("Frei")
    free_id = model.eq_view[1]
    model.select_preset(8)
    rig.idle()
    time.sleep(0.5)
    rig.idle()
    rig.lock()
    before = rig.eq_writes()
    slot = model.device.slots[1]

    # Slot-Ansicht: nichts lässt sich ändern.
    assert model.editor.kind == "slot" and not model.editor.editable
    model.update_band(1, replace(model.editor.profile.bands[1], gain=6.0))
    model.set_preamp(-5.0)
    model.reset_to_flat()
    model.auto_preamp()
    assert model.device.slots[1] == slot and model.library.find(linked.id) == linked

    # Presetwechsel, Laden, Umbenennen, Namensspeicher: jeweils nur der Hinweis.
    model.select_preset(2)
    assert model.editor.kind == "stock"  # ansehen geht, aktiviert wird nichts
    model.load_profile_to_slot(free_id, 0)
    model.rename_slot(0, "Neu")
    model.setup_long_names()
    model.push_linked_profile(1)
    assert rig.messages[-5:] == [LOCKED] * 5

    # Ein Profil, das in einem Slot steckt, ist mit gesperrt – auch das Umbenennen erreicht den Verstärker nicht.
    model.select_profile(linked.id)
    assert model.eq_view == ("preset", 8)
    model.rename_profile(linked.id, "Anders")
    assert model.library.find(linked.id).name == "Anders"

    # Freie Profile: anlegen, importieren, bearbeiten, löschen – alles erlaubt.
    model.select_profile(free_id)
    assert model.editor.kind == "profile" and model.editor.editable
    model.update_band(0, PeqBand(gain=6.0))
    assert model.library.find(free_id).bands[0].gain == 6.0
    model.import_text("Preamp: -2 dB\nFilter 1: ON PK Fc 100 Hz Gain 3 dB Q 1", "Import")
    model.confirm_import("Mein Import")
    assert [p.name for p in model.profiles] == ["Anders", "Frei", "Mein Import"]
    model.delete_profile(free_id)
    assert len(model.profiles) == 2

    time.sleep(0.7)
    rig.idle()
    assert rig.eq_writes() == before
    assert rig.memory.bytes[gaia.GET_EQ_ENABLED] == 0 and rig.memory.bytes[gaia.GET_EQ_PRESET] == 8
    assert rig.memory.names[1] == b"UserEq2"

    # Nach dem Einschalten wirkt alles wieder.
    model.controller.set_eq_enabled(True)
    until(lambda: not model.eq_locked)
    model.select_preset(2)
    until(lambda: rig.memory.bytes[gaia.GET_EQ_PRESET] == 2)


def test_a_stock_preset_has_no_curve_to_edit(rig):
    model = rig.connect()
    model.select_preset(5)
    until(lambda: rig.memory.bytes[gaia.GET_EQ_PRESET] == 5)
    editor = model.editor
    assert (editor.kind, editor.title, editor.profile, editor.editable) == ("stock", "Klassik", None, False)
    before = rig.eq_writes()
    model.update_band(0, PeqBand(gain=3.0))
    model.set_preamp(-2.0)
    model.reset_to_flat()
    model.auto_preamp()
    time.sleep(0.3)
    assert rig.eq_writes() == before
    # UserEq3 ist kein Preset, das sich wählen ließe.
    model.select_preset(9)
    assert model.eq_view == ("preset", 5)
    time.sleep(0.2)
    assert rig.memory.payloads(0xCC1A) == [b"\x05"]


def test_codec_change_power_off_and_pairing_reset_report_back(rig):
    model = rig.connect()
    model.apply_codecs(0x4F)
    until(lambda: model.device.restarting)
    until(lambda: model.status_text == "Verstärker startet neu …")  # sobald die Verbindung abgerissen ist
    until(lambda: model.device.is_connected and not model.device.restarting, timeout=10)
    rig.said("Codec-Auswahl übernommen")
    assert (model.device.codecs_enabled, model.device.codecs_extra) == (0x4F, 0)
    until(lambda: model.device.slots[1] is not None)

    model.power_off()
    until(lambda: not model.device.is_connected)
    rig.said("Der Verstärker wurde ausgeschaltet.")
    assert rig.memory.payloads(0xCC09) == [b"\x03"] and model.error_text is None

    rig.memory.powered = True
    rig.connect()
    model.reset_pairing()
    until(lambda: not model.device.is_connected)
    rig.said("Kopplung zurückgesetzt. Der Verstärker muss mit allen Geräten neu gekoppelt werden.")
    assert rig.memory.payloads(0xCC07) == [b""]
    assert rig.memory.payloads(0xCC09) == [b"\x03"]  # kein zweites Mal


def test_a_silent_device_gets_an_explanation(rig):
    rig.memory.responsive = False
    model = rig.model
    model.select_device("FIIO UTWS5", ADDRESS)
    until(lambda: model.device.error == LinkError.NOT_RESPONDING, timeout=8)
    assert model.error_text == "Der Verstärker reagiert nicht auf Befehle. Lege ihn kurz in die Ladeschale und verbinde dann neu."
    assert [frame.command for frame in rig.memory.received] == [0x0005, 0xCC05, 0xCC05, 0xCC05]


def test_a_rejected_value_is_reported_and_shown_as_it_is(rig):
    model = rig.connect()
    rig.memory.ignore_writes.add(gaia.SET_EQ_BAND)
    model.update_band(5, replace(model.editor.profile.bands[5], gain=9.0))
    rig.said("Der Verstärker hat einen Wert nicht übernommen.")
    assert model.device.slots[1].bands[5].gain == 0.0


def test_deleting_leaves_a_tombstone_and_the_device_untouched(rig):
    model = rig.connect()
    model.update_band(3, replace(model.editor.profile.bands[3], gain=4.5))
    model.save_slot_to_library(1)
    until(lambda: rig.memory.bands[1][3][0] == 45)
    rig.idle()
    profile_id = model.profiles[0].id
    before = rig.eq_writes()
    now = int(time.time() * 1000)

    model.delete_profile(profile_id)
    assert model.profiles == ()
    (deleted_id, when), = model.library.deleted
    assert deleted_id == profile_id and now <= when <= now + 5000
    assert model.settings.slot1_profile_id is None and model.link_state(1) == "none"
    time.sleep(0.3)
    assert rig.eq_writes() == before and rig.memory.bands[1][3][0] == 45
    model.delete_profile("gibt-es-nicht")
    assert len(model.library.deleted) == 1


def test_duplicating_makes_an_independent_copy(rig):
    model = rig.model
    model.create_profile("A")
    first = model.profiles[0].id
    model.update_band(0, PeqBand(gain=2.0))
    model.duplicate_profile(first, "A (Kopie)")
    copy = model.profiles[1]
    assert copy.id != first and copy.name == "A (Kopie)" and copy.bands[0].gain == 2.0 and copy.modified > 0
    assert model.eq_view == ("profile", copy.id)
    model.update_band(0, PeqBand(gain=-1.0))
    assert model.library.find(first).bands[0].gain == 2.0


def test_import_errors_become_messages(rig):
    model = rig.model
    model.import_text("nichts", "x")
    model.import_file("/nicht/vorhanden.txt")
    assert rig.messages == ["Darin wurden keine EQ-Filter erkannt.", "Die Datei konnte nicht gelesen werden."]
    assert model.pending_import is None


def test_export_and_reimport_of_all_profiles(rig, tmp_path):
    model = rig.model
    model.create_profile("A")
    model.create_profile("B")
    model.update_band(0, PeqBand(freq=40, gain=-2.5, q=0.8, type=FilterType.LOW_SHELF))
    target = tmp_path / "backup.json"
    model.write_file(str(target), eqio.to_json(model.profiles))
    model.import_file(str(target))
    model.confirm_import("")
    assert [p.name for p in model.profiles] == ["A", "B", "A", "B"]
    assert model.profiles[3].bands[0] == PeqBand(FilterType.LOW_SHELF, 40, -2.5, 0.8)
    assert len({p.id for p in model.profiles}) == 4
    assert rig.messages[-1] == "2 Profile importiert"
    # Ohne Verbindung geht das Laden in einen Slot nicht – mit Hinweis statt stiller Wirkungslosigkeit.
    model.load_profile_to_slot(model.profiles[0].id, 0)
    assert rig.messages[-1] == "Der UTWS5 ist nicht verbunden."
