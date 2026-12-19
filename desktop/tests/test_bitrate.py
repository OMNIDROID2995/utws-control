import struct

from utws5.bitrate import BitrateMeter, adapter_index, parse_counters


def test_adapter_from_bluez_path():
    assert adapter_index("/org/bluez/hci1/dev_AA_BB") == 1
    assert adapter_index(None) is None


def test_counters_sit_where_the_kernel_puts_them():
    info = bytearray(92)
    struct.pack_into("=10I", info, 52, *range(10))
    assert parse_counters(bytes(info)) == (4, 9)


def meter(samples):
    values = iter(samples)
    current = {}

    def read(_index):
        current["t"], counters = next(values)
        return counters
    return BitrateMeter(read, lambda: current["t"])


def test_sbc_xq_stream_without_packet_headers():
    # 48 kHz, Bitpool 53: 125 Pakete je Sekunde zu 3 Rahmen à 224 Byte = 672 kbit/s
    m = meter([(0, (2**32 - 10, 2**32 - 100)), (2, (240, 250 * 693 - 100))])
    assert m.sample(0) is None
    assert m.sample(0) == 672


def test_no_rate_without_playback_or_after_reset():
    m = meter([(0, (500, 9000)), (2, (502, 9100)), (4, (0, 0)), (6, None), (8, (0, 0))])
    assert [m.sample(0) for _ in range(5)] == [None] * 5
