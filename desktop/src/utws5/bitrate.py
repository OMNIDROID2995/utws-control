"""Gemessene Audio-Bitrate zum Verstärker, aus den Sendezählern des Bluetooth-Adapters.

Der Kernel zählt je Adapter gesendete Pakete und Bytes; lesen darf das jeder Benutzer. Der Zähler
gilt für den ganzen Adapter: Sendet er gleichzeitig Ton an ein anderes Gerät, zählt das mit.
"""
from __future__ import annotations

import fcntl
import re
import socket
import struct
import time

HCIGETDEVINFO = 0x800448D3
_INFO_SIZE = 92  # struct hci_dev_info
_STATS = 52  # Beginn von struct hci_dev_stats: zehn u32, darin acl_tx an Stelle 4, byte_tx an Stelle 9
# Je Paket HCI (4), L2CAP (4), RTP (12) und Nutzlast-Kopf (1): gehört nicht zum Ton.
PACKET_OVERHEAD = 21
# Darunter läuft keine Wiedergabe, nur der Steuerkanal.
MINIMUM_KBPS = 48


def adapter_index(device_path: str | None) -> int | None:
    """`/org/bluez/hci0/dev_…` → 0"""
    match = re.match(r"/org/bluez/hci(\d+)/", device_path or "")
    return int(match.group(1)) if match else None


def parse_counters(info: bytes) -> tuple[int, int]:
    stats = struct.unpack_from("=10I", info, _STATS)
    return stats[4], stats[9]


def read_counters(index: int) -> tuple[int, int] | None:
    """(gesendete Pakete, gesendete Bytes) oder None, wenn das System sie nicht hergibt."""
    try:
        with socket.socket(socket.AF_BLUETOOTH, socket.SOCK_RAW, socket.BTPROTO_HCI) as sock:
            info = bytearray(_INFO_SIZE)
            struct.pack_into("=H", info, 0, index)
            fcntl.ioctl(sock, HCIGETDEVINFO, info)
            return parse_counters(bytes(info))
    except (OSError, AttributeError, struct.error):
        return None


class BitrateMeter:
    """Liefert bei jedem `sample()` den Mittelwert seit dem vorigen Aufruf in kbit/s."""

    def __init__(self, read=read_counters, clock=time.monotonic) -> None:
        self._read = read
        self._clock = clock
        self._last: tuple[int, float, int, int] | None = None

    def reset(self) -> None:
        self._last = None

    def sample(self, index: int | None) -> int | None:
        counters = self._read(index) if index is not None else None
        if counters is None:
            self._last = None
            return None
        now, last = self._clock(), self._last
        self._last = (index, now, *counters)
        if last is None or last[0] != index or now - last[1] < 0.5:
            return None
        packets = (counters[0] - last[2]) % 2**32  # die Zähler laufen über
        octets = (counters[1] - last[3]) % 2**32
        rate = round(max(0, octets - packets * PACKET_OVERHEAD) * 8 / (now - last[1]) / 1000)
        # Über 3 Mbit/s kann Bluetooth nicht: Der Adapter wurde zurückgesetzt.
        return rate if MINIMUM_KBPS <= rate <= 3000 else None
