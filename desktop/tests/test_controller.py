"""Der Controller gegen das simulierte Gerät – ohne Oberfläche."""
import time
from dataclasses import replace

import pytest

from utws5 import gaia, names, peq
from utws5.controller import Connection, Utws5Controller
from utws5.fake import FakeMemory, FakeUtws5
from utws5.gaia import LinkError, LinkException
from utws5.peq import FilterType, PeqBand, PeqProfile
from utws5.store import Settings, settings_store

ADDRESS = "00:11:22:33:44:55"
EQ_WRITES = (0xCC18, 0xCC2B, 0xCC1A, 0xCC30)
LONG_NAME = "Audio-Technica ATH-ADX5000 (Yaxi A2000Z,AD2000X earpads) - GRAS 43AG-7 over-ear"


def until(condition, timeout=5.0):
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError("Bedingung nicht erreicht")
        time.sleep(0.01)


class Rig:
    def __init__(self) -> None:
        self.memory = FakeMemory()
        self.devices: list[FakeUtws5] = []
        self.settings = settings_store(None, default=Settings(device_address=ADDRESS))
        self.controller = Utws5Controller(self.settings, self._transport)
        self.events: list[tuple[str, dict]] = []
        self.controller.on_event = lambda event, details: self.events.append((event, details))

    def _transport(self, config) -> FakeUtws5:
        device = FakeUtws5(self.memory)
        self.devices.append(device)
        return device

    @property
    def device(self) -> FakeUtws5:
        return self.devices[-1]

    @property
    def state(self):
        return self.controller.state

    def connect(self) -> None:
        assert self.controller.connect()
        until(lambda: self.state.is_connected)
        # Verbunden ist die App schon vor dem Lesen der Slots; die Tests wollen den ganzen Stand.
        until(lambda: self.state.slots[1] is not None)

    def idle(self) -> None:
        until(lambda: self.state.pending_writes == 0)

    def event(self, name: str) -> dict:
        until(lambda: any(event == name for event, _ in self.events))
        return next(details for event, details in reversed(self.events) if event == name)

    def eq_writes(self) -> tuple[int, ...]:
        return tuple(self.memory.sent(command) for command in EQ_WRITES)


@pytest.fixture
def rig():
    rig = Rig()
    yield rig
    rig.controller.shutdown()


def test_initial_sync_reads_the_whole_device(rig):
    rig.connect()
    state = rig.state
    assert state.name == "FIIO UTWS5"
    assert (state.battery_left, state.battery_right) == (97, 100)
    assert state.ambient_level == 8 and state.media_volume == 15 and state.tone_volume == 19 and state.call_volume == 20
    assert state.button_scheme == 3 and state.leds_enabled is True and state.idle_off_minutes == 15
    assert state.balance == 0 and state.dac_filter == 1 and state.prompt_language == gaia.PROMPT_ENGLISH
    assert (state.codecs_supported, state.codecs_enabled, state.codecs_extra) == (0x4F, 0x04, 1)
    assert state.active_codec == 0x0A
    assert state.eq_enabled is True and state.eq_preset == 8 and state.active_slot == 1
    assert state.names_scheme == 0
    assert [slot.name for slot in state.slots] == ["UserEq1", "UserEq2"]
    assert all(slot.bands == peq.default_bands() and slot.master_gain == 0.0 and slot.name_kind == "plain" for slot in state.slots)
    # Erster Kontakt: Gerätezustand wird übernommen, nichts geschrieben.
    config = rig.settings.value
    assert config.ambient_configured and config.ambient_enabled and config.ambient_level == 8


def test_connecting_only_reads(rig):
    rig.connect()
    time.sleep(0.2)
    sent = [frame for frame in rig.memory.received if frame.vendor == gaia.VENDOR_FIIO]
    # Nach dem Handshake kommt zuerst die Bereitschaftsprüfung (cc05).
    assert rig.memory.received[0].command == 0x0005 and sent[0].command == 0xCC05
    reads = {0xCC00 | command for command in gaia.ALLOWED if command not in (
        gaia.SET_DAC_FILTER, gaia.SET_BALANCE, gaia.SET_MEDIA_VOLUME, gaia.SET_TONE_VOLUME, gaia.SET_CALL_VOLUME, gaia.SET_IDLE_OFF,
        gaia.SET_EQ_ENABLED, gaia.SET_EQ_BAND, gaia.SET_EQ_PRESET, gaia.SET_PROMPT_LANGUAGE, gaia.SET_LEDS, gaia.SET_AMBIENT,
        gaia.SET_CODECS, gaia.SET_EQ_MASTER_GAIN, gaia.SET_EQ_PRESET_NAME)}
    assert {frame.command for frame in sent} <= reads
    # Das Button-Schema wird gelesen, nie geschrieben; UserEq3 wird nur als Namensspeicher befragt.
    assert rig.memory.payloads(0xCC15) == [b""]
    assert rig.memory.payloads(0xCC2C) == [b"\x00", b"\x01"]


def test_a_device_that_does_not_answer_gets_three_probes_and_nothing_else(rig):
    rig.memory.responsive = False
    assert rig.controller.connect()
    until(lambda: rig.state.connection == Connection.DISCONNECTED, timeout=8)
    assert rig.state.error == LinkError.NOT_RESPONDING
    assert [frame.command for frame in rig.memory.received] == [0x0005, 0xCC05, 0xCC05, 0xCC05]
    assert rig.event("not_responding") == {}


def test_a_device_that_falls_silent_ends_the_session(rig):
    rig.connect()
    rig.idle()
    rig.memory.responsive = False
    before = len(rig.memory.received)
    rig.controller.set_media_volume(7)
    until(lambda: rig.state.connection == Connection.DISCONNECTED, timeout=10)
    assert rig.state.error == LinkError.NOT_RESPONDING
    # Der eine Befehl, dann nur noch die Bereitschaftsprüfung.
    assert [frame.command for frame in rig.memory.received[before:]] == [0xCC0C, 0xCC05, 0xCC05, 0xCC05]


def test_live_edit_reaches_the_slot_and_is_read_back(rig):
    rig.connect()
    band = PeqBand(FilterType.PEAK, 250, 4.5, 1.2)
    rig.controller.write_band(1, 3, band)
    rig.controller.write_master_gain(1, -3.0)
    until(lambda: rig.memory.bands[1][3] == (45, 250, 120, 0) and rig.memory.master[1] == -3.0)
    assert rig.state.slots[1].bands[3] == band and rig.state.slots[1].master_gain == -3.0
    assert rig.memory.bands[0] == rig.memory.bands[2]  # die anderen Slots bleiben unberührt
    # Kurz nach dem letzten Schreiben werden Status, Preset und die angefassten Werte nachgelesen.
    until(lambda: rig.memory.payloads(0xCC19)[-1:] == [b"\x01\x03"] and rig.memory.payloads(0xCC2C)[-1] == b"\x01")
    rig.idle()
    assert not any(event == "write_mismatch" for event, _ in rig.events)
    # Ein Wert, der schon so im Gerät steht, wird nicht noch einmal gesendet.
    count = rig.memory.sent(0xCC18)
    rig.controller.write_band(1, 3, band)
    time.sleep(0.2)
    assert rig.memory.sent(0xCC18) == count


def test_a_value_the_device_did_not_take_is_shown_as_it_is_in_the_device(rig):
    rig.connect()
    rig.memory.ignore_writes.add(gaia.SET_EQ_BAND)
    rig.controller.write_band(1, 5, PeqBand(FilterType.PEAK, 1000, 9.0, 1.0))
    assert rig.state.slots[1].bands[5].gain == 9.0  # zunächst optimistisch
    assert rig.event("write_mismatch") == {}
    assert rig.state.slots[1].bands[5] == peq.default_bands()[5]


def test_nothing_eq_related_is_sent_while_the_equalizer_is_off(rig):
    """Am echten UTWS5 schaltet ein geschriebenes EQ-Band den EQ von selbst ein (das simulierte
    Gerät macht das nach). Ein ausgeschalteter EQ muss deshalb aus bleiben, egal was die App aufruft."""
    rig.connect()
    controller = rig.controller
    controller.set_eq_enabled(False)
    until(lambda: rig.memory.bytes[gaia.GET_EQ_ENABLED] == 0)
    assert not controller.eq_writable
    before = rig.eq_writes()

    profile = PeqProfile(name="x", preamp=-2.0, bands=tuple(replace(b, gain=1.0) for b in peq.default_bands()))
    controller.write_band(1, 0, PeqBand(gain=6.0))
    controller.write_master_gain(1, -3.0)
    controller.write_curve(0, profile)
    assert controller.set_eq_preset(2) is False
    assert controller.load_slot(0, profile) is False
    assert controller.rename_slot(0, "Neu") is False
    assert controller.setup_long_names() is False
    time.sleep(0.8)  # länger als Schreibabstand und Nachlesen zusammen
    assert rig.eq_writes() == before == (0, 0, 0, 0)

    controller.refresh()
    rig.idle()
    assert rig.state.eq_enabled is False and rig.state.eq_preset == 8
    assert all(slot.bands == peq.default_bands() and slot.master_gain == 0.0 for slot in rig.state.slots)
    assert rig.memory.names == [b"UserEq1", b"UserEq2", b"UserEq3"]

    # Eingeschaltet geht es wieder.
    controller.set_eq_enabled(True)
    until(lambda: rig.memory.bytes[gaia.GET_EQ_ENABLED] == 1)
    controller.write_band(1, 0, PeqBand(freq=31, gain=6.0))
    until(lambda: rig.memory.sent(0xCC18) == 1)
    assert rig.state.slots[1].bands[0].gain == 6.0


def test_presets_can_be_activated_but_never_the_name_store(rig):
    rig.connect()
    assert rig.controller.set_eq_preset(2) is True
    until(lambda: rig.memory.bytes[gaia.GET_EQ_PRESET] == 2)
    assert rig.state.eq_preset == 2 and rig.state.active_slot is None
    assert rig.controller.set_eq_preset(7) is True
    until(lambda: rig.memory.bytes[gaia.GET_EQ_PRESET] == 7)
    assert rig.state.active_slot == 0
    for preset in (9, 10, -1):
        assert rig.controller.set_eq_preset(preset) is False
    time.sleep(0.2)
    assert rig.memory.payloads(0xCC1A) == [b"\x02", b"\x07"]


def test_long_names_setup_load_and_rename(rig):
    rig.connect()
    assert rig.controller.setup_long_names() is True
    assert rig.event("names_ready") == {"ok": True}
    assert rig.state.names_scheme == 2 and rig.memory.names[2] == names.MAGIC
    # Der Namensspeicher ist leer, die Slots selbst sind unverändert.
    assert all(names.unpack(rig.memory.bands[2][start:start + 5]) == b"" for start in (0, 5))
    assert rig.memory.bytes[gaia.GET_EQ_PRESET] == 8

    profile = PeqProfile(name="Truthear Hexa - 711 in-ear", preamp=-2.5,
                         bands=(PeqBand(FilterType.LOW_SHELF, 105, -2.0, 0.7),) + peq.default_bands()[1:])
    assert rig.controller.load_slot(0, profile) is True
    loaded = rig.event("slot_loaded")
    assert loaded == {"slot": 0, "ok": True, "name_ok": True, "profile_id": profile.id, "name": "Truthear Hexa - 711 in-ear"}
    assert rig.memory.names[0] == bytes.fromhex("7f0c5284")
    assert rig.memory.bands[0][0] == (-20, 105, 70, 1) and rig.memory.master[0] == -2.5
    assert rig.memory.bytes[gaia.GET_EQ_PRESET] == 7 and rig.state.eq_preset == 7
    slot = rig.state.slots[0]
    assert slot.name == profile.name and slot.name_kind == "long" and slot.same_curve(profile)

    assert rig.controller.rename_slot(0, LONG_NAME) is True
    assert rig.event("renamed") == {"slot": 0, "ok": True, "name": LONG_NAME}
    assert rig.state.slots[0].name == LONG_NAME
    assert rig.memory.names[0] == bytes.fromhex("7fcffca418ce2041")
    # Die Fortsetzung des Namens von Slot 0 liegt in den Bändern 0–4 des Namensspeichers …
    assert rig.memory.bands[2][:5] == [(-41, 2019, 142, 1), (-86, 12569, 64, 1), (-77, 3781, 183, 1), (0, 15892, 25, 0), (0, 20, 25, 0)]
    # … die von Slot 1 bleibt, wie sie war, und die Kurve von Slot 0 auch.
    assert names.unpack(rig.memory.bands[2][5:]) == b""
    assert rig.state.slots[0].same_curve(profile)

    # Ein kurzer Name steht wieder als Klartext im Feld.
    rig.events.clear()
    assert rig.controller.rename_slot(0, "Hexa") is True
    assert rig.event("renamed")["name"] == "Hexa"
    assert rig.memory.names[0] == b"Hexa" and rig.state.slots[0].name_kind == "plain"
    # UserEq3 wurde dabei nie aktiviert.
    assert b"\x09" not in rig.memory.payloads(0xCC1A)


def test_without_the_name_store_names_are_cut_to_the_field(rig):
    rig.connect()
    assert rig.controller.rename_slot(1, "Truthear Hexa") is True
    renamed = rig.event("renamed")
    assert renamed == {"slot": 1, "ok": True, "name": "Truthear"}
    assert rig.memory.names == [b"UserEq1", b"Truthear", b"UserEq3"]
    assert rig.memory.bands[2] == rig.memory.bands[0]  # UserEq3 bleibt unangetastet


def test_balance_filter_and_prompt_language(rig):
    rig.connect()
    controller = rig.controller
    controller.set_balance(-5)
    until(lambda: rig.memory.balance == b"\x00\x05")
    controller.set_balance(7)
    until(lambda: rig.memory.balance == b"\x01\x07")
    controller.set_balance(40)
    until(lambda: rig.memory.balance == b"\x01\x0c")
    assert rig.state.balance == 12
    controller.set_balance(0)
    until(lambda: rig.memory.balance == b"\x00\x00")

    controller.set_dac_filter(3)
    controller.set_dac_filter(4)  # gibt es nicht
    controller.set_prompt_language(gaia.PROMPT_CHINESE)
    controller.set_prompt_language(3)  # gibt es nicht
    until(lambda: rig.memory.bytes[gaia.GET_DAC_FILTER] == 3 and rig.memory.bytes[gaia.GET_PROMPT_LANGUAGE] == 2)
    rig.idle()
    assert rig.memory.payloads(0xCC01) == [b"\x03"] and rig.memory.payloads(0xCC1C) == [b"\x02"]
    assert rig.state.dac_filter == 3 and rig.state.prompt_language == 2

    controller.refresh()
    rig.idle()
    assert (rig.state.balance, rig.state.dac_filter, rig.state.prompt_language) == (0, 3, 2)


def test_codec_change_restarts_the_device_and_reconnects(rig):
    rig.controller.RETRY_DELAY_S = 0.1
    rig.connect()
    assert rig.controller.set_codecs(0x4F | 0x10) is True  # Bits außerhalb der Maske fallen weg
    until(lambda: rig.state.restarting)
    until(lambda: rig.state.is_connected and not rig.state.restarting, timeout=10)
    assert rig.event("codecs") == {"ok": True, "reason": "readback"}
    assert rig.memory.payloads(0xCC28) == [b"\x4f"]
    assert (rig.state.codecs_enabled, rig.state.codecs_extra) == (0x4F, 0)
    assert len(rig.devices) >= 2  # neue Verbindung


def test_codec_change_that_the_device_drops_is_reported(rig):
    rig.controller.RETRY_DELAY_S = 0.1
    rig.connect()
    assert rig.controller.set_codecs(0x06) is True
    until(lambda: rig.state.restarting)
    rig.memory.codecs = b"\x04\x00"  # der Verstärker kommt mit der alten Auswahl zurück
    until(lambda: rig.state.is_connected and not rig.state.restarting, timeout=10)
    assert rig.event("codecs") == {"ok": False, "reason": "readback"}
    assert rig.state.codecs_enabled == 0x04


def test_power_off_sends_exactly_03_and_ends_without_an_error(rig):
    rig.connect()
    assert rig.controller.power_off() is True
    until(lambda: rig.state.connection == Connection.DISCONNECTED)
    assert rig.memory.payloads(0xCC09) == [b"\x03"]
    assert rig.state.error is None
    assert rig.event("powered_off") == {}
    assert rig.memory.sent(0xCC07) == 0


def test_reset_pairing_sends_an_empty_payload(rig):
    rig.connect()
    assert rig.controller.reset_pairing() is True
    until(lambda: rig.state.connection == Connection.DISCONNECTED)
    assert rig.memory.payloads(0xCC07) == [b""]
    assert rig.state.error is None
    assert rig.event("pairing_reset") == {}
    assert rig.memory.sent(0xCC09) == 0
    # Danach scheitert jeder neue Versuch – und die App versucht es nicht von selbst.
    time.sleep(0.3)
    assert len(rig.devices) == 1


def test_nothing_destructive_happens_on_its_own(rig):
    rig.connect()
    controller = rig.controller
    controller.set_media_volume(9)
    controller.set_ambient_level(12)
    controller.set_leds_enabled(False)
    controller.set_idle_off_minutes(20)
    controller.write_curve(1, PeqProfile(name="x", preamp=-1.0, bands=tuple(replace(b, gain=2.0) for b in peq.default_bands())))
    controller.set_eq_preset(3)
    controller.refresh()
    rig.idle()
    time.sleep(0.6)
    rig.idle()
    commands = {frame.command for frame in rig.memory.received}
    assert not commands & {0xCC07, 0xCC09, 0xCC28, 0xCC14}
    assert rig.memory.payloads(0xCC15) == [b""] * rig.memory.sent(0xCC15)
    assert all(frame.command & 0xFF in gaia.ALLOWED for frame in rig.memory.received[1:])


def test_dragging_a_slider_only_sends_the_newest_value(rig):
    rig.connect()
    rig.idle()
    for value in range(1, 21):
        rig.controller.set_media_volume(value)
    rig.idle()
    time.sleep(0.1)
    sent = [payload[0] for payload in rig.memory.payloads(0xCC0C)]
    assert sent[-1] == 20 and len(sent) < 20
    assert rig.state.media_volume == 20


def test_ambient_is_reapplied_after_reconnect_and_follows_the_button(rig):
    rig.connect()
    controller, settings, memory = rig.controller, rig.settings, rig.memory
    controller.set_ambient_level(14)
    until(lambda: memory.sent(0xCC24) == 1)
    assert settings.value.ambient_level == 14 and settings.value.ambient_enabled

    # Knopf am Gerät: aus …
    rig.device.press_ambient_button()
    until(lambda: rig.state.ambient_level == 0)
    until(lambda: settings.value.ambient_enabled is False)
    # … und wieder an: das Gerät nimmt Stufe 8, ohne Remap bleibt das so.
    rig.device.press_ambient_button()
    until(lambda: rig.state.ambient_level == 8)
    until(lambda: settings.value.ambient_enabled is True)
    time.sleep(0.15)
    assert memory.sent(0xCC24) == 1

    # Mit Remap schreibt die App den Wunschpegel nach.
    settings.update(lambda s: replace(s, button_remap=True))
    rig.device.press_ambient_button()
    rig.device.press_ambient_button()
    until(lambda: memory.sent(0xCC24) == 2)
    until(lambda: rig.state.ambient_level == 14)

    # Gerät aus/an: fällt auf 8 zurück, die App stellt 14 wieder her.
    controller.shutdown()
    until(lambda: rig.state.connection == Connection.DISCONNECTED)
    memory.ambient = gaia.AMBIENT_BUTTON_LEVEL
    rig.connect()
    assert memory.sent(0xCC24) == 3 and memory.ambient == 14 and rig.state.ambient_level == 14


def test_the_active_codec_follows_the_device(rig):
    rig.connect()
    rig.device.announce_codec(0x03)
    until(lambda: rig.state.active_codec == 0x03)


def test_failed_connect_reports_the_reason_and_retries():
    class Dead:
        attempts = 0

        def open(self):
            Dead.attempts += 1
            raise LinkException(LinkError.CONNECT_FAILED)

        def read(self):
            return b""

        def write(self, data):
            raise OSError

        def close(self):
            pass

    settings = settings_store(None, default=Settings(device_address=ADDRESS))
    controller = Utws5Controller(settings, lambda config: Dead())
    controller.RETRY_DELAY_S = 0.05
    assert controller.connect(retries=2)
    until(lambda: controller.state.connection == Connection.DISCONNECTED)
    assert controller.state.error == LinkError.CONNECT_FAILED
    assert Dead.attempts == 3


def test_without_a_device_nothing_is_started():
    controller = Utws5Controller(settings_store(None), lambda config: FakeUtws5())
    assert controller.connect() is False
    assert controller.state.error == LinkError.NO_DEVICE


def test_losing_the_link_ends_the_session(rig):
    rig.connect()
    rig.device.close()  # Gerät außer Reichweite
    until(lambda: rig.state.connection == Connection.DISCONNECTED)
    assert rig.state.error == LinkError.LINK_LOST
    # Schreiben ohne Verbindung tut nichts und wirft nicht.
    rig.controller.set_media_volume(3)
    rig.controller.write_band(0, 0, PeqBand(gain=3.0))
    assert rig.controller.power_off() is False and rig.controller.reset_pairing() is False
    assert rig.controller.set_codecs(0x04) is False
