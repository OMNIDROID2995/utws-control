"""Simulierter UTWS5 für die Tests.

Antwortet so, wie es die Mitschnitte zeigen – inklusive des auf zwei Frames verteilten
Gerätenamens, der Fehlerantwort `cd<id|0x80>` bei fehlenden Argumenten, des Neustarts nach
einer Codec-Änderung und des Verbindungsabbruchs nach Ausschalten oder Kopplungs-Reset.

`FakeMemory` ist das, was der Verstärker über Verbindungen hinweg behält; jede Verbindung ist ein
eigenes `FakeUtws5` auf demselben Speicher.
"""
from __future__ import annotations

import queue
import threading
import time

from . import gaia, peq
from .gaia import GaiaFrame, LinkError, LinkException

RawBand = tuple[int, int, int, int]


def _default_slot() -> list[RawBand]:
    return [(0, band.freq, 141, 0) for band in peq.default_bands()]


class FakeMemory:
    RESTART_S = 0.3

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.ambient = gaia.AMBIENT_BUTTON_LEVEL
        self.bytes = {
            gaia.GET_MEDIA_VOLUME: 0x0F,
            gaia.GET_TONE_VOLUME: 0x13,
            gaia.GET_CALL_VOLUME: 0x14,
            gaia.GET_IDLE_OFF: 0x0F,
            gaia.GET_BUTTON_SCHEME: 0x03,
            gaia.GET_EQ_ENABLED: 0x01,
            gaia.GET_LEDS: 0x01,
            gaia.GET_DAC_FILTER: 0x01,
            gaia.GET_EQ_PRESET: 0x08,
            gaia.GET_PROMPT_LANGUAGE: 0x01,
            gaia.GET_SUPPORTED_CODECS: 0x4F,
            gaia.GET_ACTIVE_CODEC: 0x0A,
        }
        self.balance = b"\x00\x00"
        self.codecs = b"\x04\x01"
        self.names = [b"UserEq1", b"UserEq2", b"UserEq3"]
        self.bands: list[list[RawBand]] = [_default_slot() for _ in range(3)]
        self.master = [0.0, 0.0]
        # Alle Requests, die je angekommen sind, über alle Verbindungen (für Tests).
        self.received: list[GaiaFrame] = []
        # False: Handshake klappt, aber kein FiiO-Befehl wird beantwortet (hängender Feature-Handler).
        self.responsive = True
        self.powered = True
        self.paired = True
        self.restart_until = 0.0
        # IDs, deren Schreibbefehl quittiert, aber nicht übernommen wird (für die Readback-Prüfung).
        self.ignore_writes: set[int] = set()

    def sent(self, command: int) -> int:
        """Wie oft ein Befehl (z. B. 0xCC18) angekommen ist."""
        with self.lock:
            return sum(1 for frame in self.received if frame.command == command)

    def payloads(self, command: int) -> list[bytes]:
        with self.lock:
            return [frame.payload for frame in self.received if frame.command == command]


class FakeUtws5:
    def __init__(self, memory: FakeMemory | None = None) -> None:
        self.memory = memory or FakeMemory()
        self._incoming: queue.Queue[bytes] = queue.Queue()
        self._parser = gaia.GaiaStreamParser()

    # --------------------------------------------------------------- GaiaTransport

    def open(self) -> None:
        m = self.memory
        if not m.powered or not m.paired or time.monotonic() < m.restart_until:
            raise LinkException(LinkError.CONNECT_FAILED, "simuliert: nicht erreichbar")

    def read(self) -> bytes:
        return self._incoming.get()

    def write(self, data: bytes) -> None:
        for frame in self._parser.feed(data):
            with self.memory.lock:
                self.memory.received.append(frame)
            self._handle(frame)

    def close(self) -> None:
        self._incoming.put(b"")

    # --------------------------------------------------------------------- Gerät

    @property
    def received(self) -> list[GaiaFrame]:
        return self.memory.received

    def sent(self, command: int) -> int:
        return self.memory.sent(command)

    def press_ambient_button(self) -> None:
        """Simuliert den Hardware-Knopf: das Gerät meldet den neuen Pegel unaufgefordert."""
        m = self.memory
        m.ambient = gaia.AMBIENT_BUTTON_LEVEL if m.ambient == 0 else 0
        self._reply(gaia.GET_AMBIENT, bytes((m.ambient,)))

    def announce_codec(self, codec: int) -> None:
        """Simuliert einen neu ausgehandelten A2DP-Codec (`cd2a` unaufgefordert)."""
        self.memory.bytes[gaia.GET_ACTIVE_CODEC] = codec
        self._reply(gaia.GET_ACTIVE_CODEC, bytes((codec,)))

    def _reply(self, command_id: int, payload: bytes = b"") -> None:
        self._incoming.put(GaiaFrame(gaia.VENDOR_FIIO, gaia.RESPONSE | command_id, payload).encode())

    def _drop_link(self, delay: float = 0.05) -> None:
        timer = threading.Timer(delay, self.close)
        timer.daemon = True
        timer.start()

    def _handle(self, frame: GaiaFrame) -> None:
        m = self.memory
        if frame.vendor == gaia.VENDOR_QTIL and frame.command == 0x0005:
            self._incoming.put(GaiaFrame(gaia.VENDOR_QTIL, 0x8005, b"\x01").encode())
            return
        if frame.vendor != gaia.VENDOR_FIIO or frame.command & 0xFF00 != gaia.REQUEST or not m.responsive:
            return
        cid = frame.command & 0xFF
        p = frame.payload
        ignored = cid in m.ignore_writes

        def error() -> None:
            self._reply(cid | gaia.ERROR_BIT)

        if cid == gaia.GET_BATTERY:
            self._reply(cid, b"\x61\x64")
        elif cid == gaia.GET_NAME:
            name = b"FIIO UTWS5"
            full = bytes((0xFF, len(name))) + name + b"\xff"
            self._reply(cid, full[:10])
            self._reply(cid, full[10:])
        elif cid == gaia.SET_AMBIENT:
            m.ambient = min(p[0], gaia.AMBIENT_MAX)
            self._reply(cid)
        elif cid == gaia.GET_AMBIENT:
            self._reply(cid, bytes((m.ambient,)))
        elif cid in (gaia.SET_MEDIA_VOLUME, gaia.SET_TONE_VOLUME, gaia.SET_CALL_VOLUME, gaia.SET_IDLE_OFF,
                     gaia.SET_EQ_ENABLED, gaia.SET_LEDS, gaia.SET_DAC_FILTER, gaia.SET_EQ_PRESET, gaia.SET_PROMPT_LANGUAGE):
            if not p:
                return error()
            if not ignored:
                m.bytes[cid + 1] = p[0]
            self._reply(cid)
        elif cid == gaia.SET_BALANCE:
            if len(p) < 2:
                return error()
            m.balance = bytes(p[:2])
            self._reply(cid)
        elif cid == gaia.GET_BALANCE:
            self._reply(cid, m.balance)
        elif cid == gaia.SET_CODECS:
            if not p:
                return error()
            # Wie im Mitschnitt: quittieren, das zweite Byte fällt auf 00, kurz darauf startet der Verstärker neu.
            m.codecs = bytes((p[0], 0))
            m.restart_until = time.monotonic() + m.RESTART_S
            self._reply(cid)
            self._drop_link()
        elif cid == gaia.GET_CODECS:
            self._reply(cid, m.codecs)
        elif cid == gaia.SHUTDOWN:
            if p != gaia.SHUTDOWN_ARGUMENT:
                return error()
            m.powered = False
            self._reply(cid)
            self._drop_link()
        elif cid == gaia.RESET_PAIRING:
            m.paired = False
            self._reply(cid)
            self._drop_link()
        elif cid == gaia.SET_EQ_BAND:
            values = peq.decode_raw_band(p)
            if values is None or p[0] > 2 or p[1] >= gaia.EQ_BANDS:
                return error()
            if not ignored:
                m.bands[p[0]][p[1]] = values
            # Wie die echte Firmware: Ein geschriebenes Band schaltet den EQ ein.
            m.bytes[gaia.GET_EQ_ENABLED] = 1
            self._reply(cid)
        elif cid == gaia.GET_EQ_BAND:
            if len(p) < 2 or p[0] > 2 or p[1] >= gaia.EQ_BANDS:
                return error()
            self._reply(cid, peq.encode_raw_band(p[0], p[1], m.bands[p[0]][p[1]]))
        elif cid == gaia.SET_EQ_MASTER_GAIN:
            value = peq.decode_master_gain(p)
            if value is None or p[0] > 1:
                return error()
            if not ignored:
                m.master[p[0]] = value
            self._reply(cid)
        elif cid == gaia.GET_EQ_MASTER_GAIN:
            if not p or p[0] > 1:
                return error()
            self._reply(cid, peq.encode_master_gain(p[0], m.master[p[0]]))
        elif cid == gaia.GET_EQ_PRESET_NAME:
            if not p or p[0] > 2:
                return error()
            self._reply(cid, bytes((p[0],)) + m.names[p[0]])
        elif cid == gaia.SET_EQ_PRESET_NAME:
            if len(p) < 2 or p[0] > 2:
                return error()
            # C-String: endet am ersten Nullbyte, höchstens acht Byte.
            m.names[p[0]] = bytes(p[1:9]).split(b"\0")[0]
            self._reply(cid)
        elif cid in m.bytes:
            self._reply(cid, bytes((m.bytes[cid],)))
        else:
            error()
