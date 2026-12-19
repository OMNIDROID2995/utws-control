"""Prüft Kodierung und Ablauf gegen die Roh-Frames aus UTWS5_GAIA_Reverse_Engineering.md."""
import queue

import pytest

from utws5 import gaia, peq
from utws5.fake import FakeUtws5
from utws5.gaia import GaiaClient, GaiaCommandException, GaiaFrame, GaiaStreamParser
from utws5.peq import FilterType, PeqBand


def hx(text: str) -> bytes:
    return bytes.fromhex(text.replace(" ", ""))


@pytest.fixture
def link():
    device = FakeUtws5()
    notifications: queue.Queue = queue.Queue()
    client = GaiaClient(device, on_notification=notifications.put)
    client.open()
    yield client, device, notifications
    client.close()


def test_frames_match_the_captured_bytes():
    assert GaiaFrame(gaia.VENDOR_QTIL, 0x0005, version=1).to_hex() == "ff 01 00 00 00 0a 00 05"
    assert GaiaFrame(gaia.VENDOR_FIIO, 0xCC24, b"\x10").to_hex() == "ff 03 00 01 00 1d cc 24 10"
    assert GaiaFrame(gaia.VENDOR_FIIO, 0xCC25).to_hex() == "ff 03 00 00 00 1d cc 25"


def test_band_payload_matches_the_documented_example():
    # Band 0 → +12 dB / 50 Hz / Q 0,5 / Peak
    payload = peq.encode_band(1, 0, PeqBand(FilterType.PEAK, freq=50, gain=12, q=0.5))
    assert GaiaFrame(gaia.VENDOR_FIIO, 0xCC18, payload).to_hex() == "ff 03 00 09 00 1d cc 18 01 00 00 78 00 32 00 32 00"

    negative = peq.encode_band(1, 3, PeqBand(FilterType.HIGH_SHELF, freq=10000, gain=-12, q=1.41))
    assert negative.hex(" ") == "01 03 ff 88 27 10 00 8d 02"
    assert peq.decode_band(negative) == (3, PeqBand(FilterType.HIGH_SHELF, 10000, -12.0, 1.41))


def test_master_gain_uses_tenths_of_a_decibel():
    assert peq.encode_master_gain(1, -12).hex(" ") == "01 ff 88"
    assert peq.decode_master_gain(hx("01 ff 88")) == -12.0
    assert peq.decode_master_gain(hx("ff df")) == -3.3


def test_parser_handles_split_joined_and_0xff_containing_frames():
    parser = GaiaStreamParser()
    # Gerätename: zwei Frames, Payload beginnt und endet mit 0xff.
    stream = hx("ff03000a001dcd21 ff0a4649494f20555457") + hx("ff030003001dcd21 5335ff") + hx("ff030001001dcd25 08")
    assert parser.feed(stream[:11]) == []
    rest = parser.feed(stream[11:])
    assert len(rest) == 3
    assert rest[0].command == 0xCD21 and len(rest[0].payload) == 10
    assert rest[1].payload == hx("5335ff")
    assert rest[2].command == 0xCD25 and rest[2].payload == b"\x08"


def test_parser_resynchronises_after_garbage():
    frames = GaiaStreamParser().feed(hx("00 12 ff 07") + hx("ff030001001dcd25 10"))
    assert len(frames) == 1 and frames[0].payload == b"\x10"


def test_whitelist_rejects_unknown_and_dangerous_requests(link):
    client, device, _ = link
    rejected = (
        (0x09, b"\x03"),   # Ausschalten geht nie über request()
        (0x07, b""),       # Kopplung zurücksetzen auch nicht
        (0x01, b""),       # cc01 ohne Payload ist am Gerät eine Aktion, kein Lesebefehl
        (0x01, b"\x04"),   # es gibt nur die Filter 0..3
        (0x14, b"\x01"),   # unbekannte ID
        (0x15, b"\x01"),   # Button-Schema schreiben
        (0x15, b"\x03"),   # … auch nicht mit dem Wert, der schon gilt
        (0x1A, b"\x09"),   # UserEq3 ist Namensspeicher und wird nie aktiviert
        (0x1A, b""),
        (0x28, b"\x10"),   # Bit außerhalb der Codec-Maske 0x4f
        (0x28, b"\x80"),
        (0x28, b"\x04\x00"),
        (0x2B, b"\x02\x00\x00"),  # Master-Gain gibt es nur für die Slots 0 und 1
        (0x2C, b"\x02"),
        (0x18, bytes((3, 0, 0, 0, 0, 100, 0, 100, 0))),  # Slot 3 gibt es nicht
        (0x18, bytes((0, 10, 0, 0, 0, 100, 0, 100, 0))),  # Band 10 auch nicht
        (0x30, b"\x00kurz"),  # Namensfeld ist immer acht Byte
        (0x0A, b"\x02\x05"),  # Balance: Seite 0 oder 1
        (0x0A, b"\x00\x0d"),  # … und höchstens 12 dB
        (0x12, b"\x1f"),
        (0x00, b""), (0x03, b""), (0x04, b""), (0x06, b""), (0x08, b""), (0x20, b""), (0x22, b""), (0x23, b""),
        (0x26, b""), (0x27, b""), (0x2D, b""), (0x31, b""), (0x7F, b""),
    )
    for command_id, payload in rejected:
        with pytest.raises(ValueError):
            client.request(command_id, payload)
    # Abgelehnt heißt: gar nicht erst gesendet. Am Gerät kam nur der Handshake an.
    assert [frame.command for frame in device.received] == [0x0005]


def test_whitelist_is_exactly_the_documented_command_set():
    known = {
        0x01, 0x02, 0x05, 0x0A, 0x0B, 0x0C, 0x0D, 0x0E, 0x0F, 0x10, 0x11, 0x12, 0x13, 0x15, 0x16, 0x17, 0x18, 0x19,
        0x1A, 0x1B, 0x1C, 0x1D, 0x1E, 0x1F, 0x21, 0x24, 0x25, 0x28, 0x29, 0x2A, 0x2B, 0x2C, 0x2E, 0x2F, 0x30,
    }
    assert set(gaia.ALLOWED) == known
    # Das Button-Schema ist nur lesbar: genau die leere Payload geht durch.
    check = gaia.ALLOWED[gaia.GET_BUTTON_SCHEME]
    assert check(b"") and not any(check(bytes((value,))) for value in range(256))
    # Die beiden Aktionsbefehle stehen nicht auf der Whitelist, sondern haben ihren eigenen Weg mit fester Payload.
    assert gaia.DESTRUCTIVE == {0x09: b"\x03", 0x07: b""}
    assert not set(gaia.DESTRUCTIVE) & set(gaia.ALLOWED)
    # Lesebefehle ohne Argument nehmen auch keines.
    for command_id in (0x02, 0x05, 0x0B, 0x17, 0x1B, 0x1D, 0x29, 0x2A, 0x2E):
        assert gaia.ALLOWED[command_id](b"") and not gaia.ALLOWED[command_id](b"\x00")
    # Presets: 0..8, nie 9.
    assert [value for value in range(256) if gaia.ALLOWED[gaia.SET_EQ_PRESET](bytes((value,)))] == list(range(9))
    # Codecs: jede Teilmenge von 0x4f, sonst nichts.
    assert all(gaia.ALLOWED[gaia.SET_CODECS](bytes((mask,))) == (mask & ~0x4F == 0) for mask in range(256))


def test_destructive_commands_only_go_out_with_their_fixed_payload(link):
    client, device, _ = link
    for command_id in (0x01, 0x15, 0x18, 0x1A, 0x28, 0x08, 0x0A):
        with pytest.raises(ValueError):
            client.destructive(command_id)
    assert device.sent(0xCC09) == 0 and device.sent(0xCC07) == 0

    assert client.destructive(gaia.SHUTDOWN) == b""
    assert device.memory.payloads(0xCC09) == [b"\x03"]


def test_reset_pairing_is_sent_with_an_empty_payload():
    device = FakeUtws5()
    client = GaiaClient(device)
    client.open()
    try:
        assert client.destructive(gaia.RESET_PAIRING) == b""
        assert device.memory.payloads(0xCC07) == [b""]
        assert device.memory.paired is False
    finally:
        client.close()


def test_client_talks_to_the_simulated_device(link):
    client, device, _ = link
    assert device.received[0].command == 0x0005 and device.received[0].version == 1

    client.request(gaia.SET_AMBIENT, b"\x10")
    assert client.request(gaia.GET_AMBIENT) == b"\x10"

    name = client.request(gaia.GET_NAME, is_complete=lambda d: len(d) >= 2 and len(d) >= 2 + d[1])
    assert name[2:2 + name[1]] == b"FIIO UTWS5"

    # Slot-Byte 1 ist UserEq2; das alte „Preset 1“ der 0.1-Apps war genau dieser Slot.
    band = PeqBand(FilterType.LOW_SHELF, 105, 3.3, 0.7)
    client.request(gaia.SET_EQ_BAND, peq.encode_band(1, 4, band))
    assert peq.decode_band(client.request(gaia.GET_EQ_BAND, bytes((1, 4)))) == (4, band)
    assert peq.decode_band(client.request(gaia.GET_EQ_BAND, bytes((0, 4))))[1].gain == 0.0

    assert client.request(gaia.GET_EQ_PRESET_NAME, b"\x01") == b"\x01UserEq2"
    client.request(gaia.SET_EQ_PRESET_NAME, b"\x00Hexa\x00\x00\x00\x00")
    assert client.request(gaia.GET_EQ_PRESET_NAME, b"\x00") == b"\x00Hexa"

    client.request(gaia.SET_BALANCE, b"\x01\x07")
    assert client.request(gaia.GET_BALANCE) == b"\x01\x07"
    client.request(gaia.SET_DAC_FILTER, b"\x03")
    assert client.request(gaia.GET_DAC_FILTER) == b"\x03"
    assert client.request(gaia.GET_SUPPORTED_CODECS) == b"\x4f"
    assert client.request(gaia.GET_CODECS) == b"\x04\x01"
    assert client.request(gaia.GET_ACTIVE_CODEC) == b"\x0a"


def test_device_errors_surface_without_killing_the_link(link):
    client, device, _ = link
    # Kennt das Gerät einen Befehl nicht, antwortet es mit cd<id|0x80> – die Verbindung bleibt.
    device.memory.bytes.pop(gaia.GET_LEDS)
    with pytest.raises(GaiaCommandException) as error:
        client.request(gaia.GET_LEDS)
    assert not error.value.timeout
    assert client.request(gaia.GET_BATTERY) == b"\x61\x64"


def test_ready_check_tells_a_silent_device_from_a_working_one():
    device = FakeUtws5()
    client = GaiaClient(device)
    client.open()
    try:
        assert client.ready_check(timeout=0.2) == b"\x61\x64"
        device.memory.responsive = False
        before = len(device.received)
        assert client.ready_check(tries=3, timeout=0.1) is None
        # Drei Versuche mit cc05, sonst nichts.
        assert [frame.command for frame in device.received[before:]] == [0xCC05] * 3
    finally:
        client.close()


def test_codec_change_drops_the_link_and_the_device_is_away_for_a_while():
    device = FakeUtws5()
    client = GaiaClient(device)
    client.open()
    client.request(gaia.SET_CODECS, b"\x4f")
    assert client.closed.wait(2.0)
    with pytest.raises(gaia.LinkException):
        GaiaClient(FakeUtws5(device.memory)).open()
    assert device.memory.codecs == b"\x4f\x00"


def test_button_presses_arrive_as_notifications(link):
    _, device, notifications = link
    device.press_ambient_button()
    frame = notifications.get(timeout=2)
    assert frame.command == 0xCD25 and frame.payload == b"\x00"


def test_request_after_close_reports_a_lost_link(link):
    client, _, _ = link
    client.close()
    with pytest.raises(gaia.LinkException) as error:
        client.request(gaia.GET_BATTERY)
    assert error.value.reason == gaia.LinkError.LINK_LOST
