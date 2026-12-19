"""GAIA v3 über RFCOMM, wie es der FiiO UTWS5 spricht (siehe docs/PROTOCOL.md).

Frame:
    0      SOF 0xFF
    1      Version (3; der Init-Handshake nutzt 1)
    2      Flags (beobachtet immer 0, Bit 0 = Checksum-Byte am Ende)
    3      Payload-Länge
    4..5   Vendor-ID, Big-Endian
    6..7   Command-ID, Big-Endian
    8..    Payload

Request = 0xCC<id>, Response = 0xCD<id>, Fehler = 0xCD<id | 0x80>.
SET-Befehle haben meist gerade IDs und das GET die ID + 1 – aber nicht durchgehend (cc01/cc02,
cc2f/cc30, cc2b/cc2c); deshalb gilt die feste Tabelle unten, keine Regel.
"""
from __future__ import annotations

import enum
import errno
import os
import select
import socket
import threading
from dataclasses import dataclass
from typing import Callable, Protocol

SPP_UUID = "00001101-0000-1000-8000-00805f9b34fb"

VENDOR_QTIL = 0x000A
VENDOR_FIIO = 0x001D

REQUEST = 0xCC00
RESPONSE = 0xCD00
ERROR_BIT = 0x0080

SET_DAC_FILTER = 0x01
GET_DAC_FILTER = 0x02
GET_BATTERY = 0x05
RESET_PAIRING = 0x07
SHUTDOWN = 0x09
SET_BALANCE = 0x0A
GET_BALANCE = 0x0B
SET_MEDIA_VOLUME = 0x0C
GET_MEDIA_VOLUME = 0x0D
SET_TONE_VOLUME = 0x0E
GET_TONE_VOLUME = 0x0F
SET_CALL_VOLUME = 0x10
GET_CALL_VOLUME = 0x11
SET_IDLE_OFF = 0x12
GET_IDLE_OFF = 0x13
GET_BUTTON_SCHEME = 0x15
SET_EQ_ENABLED = 0x16
GET_EQ_ENABLED = 0x17
SET_EQ_BAND = 0x18
GET_EQ_BAND = 0x19
SET_EQ_PRESET = 0x1A
GET_EQ_PRESET = 0x1B
SET_PROMPT_LANGUAGE = 0x1C
GET_PROMPT_LANGUAGE = 0x1D
SET_LEDS = 0x1E
GET_LEDS = 0x1F
GET_NAME = 0x21
SET_AMBIENT = 0x24
GET_AMBIENT = 0x25
SET_CODECS = 0x28
GET_CODECS = 0x29
GET_ACTIVE_CODEC = 0x2A
SET_EQ_MASTER_GAIN = 0x2B
GET_EQ_MASTER_GAIN = 0x2C
GET_SUPPORTED_CODECS = 0x2E
GET_EQ_PRESET_NAME = 0x2F
SET_EQ_PRESET_NAME = 0x30

EQ_BANDS = 10
# Slot-Byte der User-Presets in cc18/cc19/cc2b/cc2c/cc2f/cc30: 0 = UserEq1, 1 = UserEq2, 2 = UserEq3.
# UserEq3 dient nur als Speicher für lange Namen (NameExt2) und wird nie aktiviert.
EQ_SLOTS = 2
NAME_STORE_SLOT = 2
# cc1a/cc1b zählen anders: 0..6 feste Presets, 7 = UserEq1, 8 = UserEq2, 9 = UserEq3.
STOCK_PRESETS = ("Jazz", "Pop", "Rock", "Dance", "R&B", "Classic", "Hip-Hop")
FIRST_USER_PRESET = 7
NAME_STORE_PRESET = 9
PRESET_NAME_BYTES = 8

DAC_FILTERS = ("Sharp Roll-Off", "Slow Roll-Off", "Short Delay Sharp Roll-Off", "Short Delay Slow Roll-Off")
BALANCE_MAX = 12
PROMPT_ENGLISH = 1
PROMPT_CHINESE = 2

# Bits der Codec-Maske (cc28/cc29/cc2e). SBC ist immer an und hat kein Bit; die Bits 4, 5 und 7 sind unbenutzt.
CODEC_BITS = ((0x04, "LDAC"), (0x40, "LHDC"), (0x01, "aptX Adaptive"), (0x08, "aptX"), (0x02, "AAC"))
CODEC_MASK = 0x4F
# cc2a: gerade ausgehandelter A2DP-Codec. Die Werte für aptX Adaptive und LHDC sind nicht belegt.
ACTIVE_CODECS = {0x01: "SBC", 0x03: "AAC", 0x05: "aptX", 0x0A: "LDAC"}
SHUTDOWN_ARGUMENT = b"\x03"


def _length(count: int):
    return lambda payload: len(payload) == count


def _byte(low: int, high: int):
    return lambda payload: len(payload) == 1 and low <= payload[0] <= high


# Whitelist: Befehls-ID → Prüfung der Payload. Alles andere lehnt GaiaClient ab.
#
# Das ist Absicht und kein Komfort-Feature: Leere Frames an unbekannte IDs sind am Gerät teils
# Aktionen (cc07 ohne Payload = Kopplung zurücksetzen, cc01 = DAC-Filter setzen), das
# Button-Schema (cc15) darf nie geschrieben werden, weil sonst der Hardware-Trigger fürs Ambient
# wegfällt, und UserEq3 (cc1a 09) wird nie aktiviert. Neue Befehle erst hier eintragen, wenn sie
# per Mitschnitt gesichert sind.
ALLOWED = {
    SET_DAC_FILTER: _byte(0, len(DAC_FILTERS) - 1), GET_DAC_FILTER: _length(0),
    GET_BATTERY: _length(0),
    SET_BALANCE: lambda p: len(p) == 2 and p[0] in (0, 1) and p[1] <= BALANCE_MAX, GET_BALANCE: _length(0),
    SET_MEDIA_VOLUME: _length(1), GET_MEDIA_VOLUME: _length(0),
    SET_TONE_VOLUME: _length(1), GET_TONE_VOLUME: _length(0),
    SET_CALL_VOLUME: _length(1), GET_CALL_VOLUME: _length(0),
    SET_IDLE_OFF: _byte(0, 30), GET_IDLE_OFF: _length(0),
    GET_BUTTON_SCHEME: _length(0),
    SET_EQ_ENABLED: _byte(0, 1), GET_EQ_ENABLED: _length(0),
    SET_EQ_BAND: lambda p: len(p) == 9 and p[0] <= NAME_STORE_SLOT and p[1] < EQ_BANDS,
    GET_EQ_BAND: lambda p: len(p) == 2 and p[0] <= NAME_STORE_SLOT and p[1] < EQ_BANDS,
    SET_EQ_PRESET: _byte(0, NAME_STORE_PRESET - 1), GET_EQ_PRESET: _length(0),
    SET_PROMPT_LANGUAGE: _byte(PROMPT_ENGLISH, PROMPT_CHINESE), GET_PROMPT_LANGUAGE: _length(0),
    SET_LEDS: _byte(0, 1), GET_LEDS: _length(0),
    GET_NAME: _length(0),
    SET_AMBIENT: _length(1), GET_AMBIENT: _length(0),
    SET_CODECS: lambda p: len(p) == 1 and p[0] & ~CODEC_MASK == 0, GET_CODECS: _length(0),
    GET_ACTIVE_CODEC: _length(0), GET_SUPPORTED_CODECS: _length(0),
    SET_EQ_MASTER_GAIN: lambda p: len(p) == 3 and p[0] < EQ_SLOTS, GET_EQ_MASTER_GAIN: _byte(0, EQ_SLOTS - 1),
    GET_EQ_PRESET_NAME: _byte(0, NAME_STORE_SLOT),
    SET_EQ_PRESET_NAME: lambda p: len(p) == 1 + PRESET_NAME_BYTES and p[0] <= NAME_STORE_SLOT,
}

# Befehle, die den Verstärker ausschalten oder alle Kopplungen löschen. Sie gehen nur mit genau dieser
# Payload und nur über GaiaClient.destructive() raus – nie über request(), nie automatisch.
DESTRUCTIVE = {SHUTDOWN: SHUTDOWN_ARGUMENT, RESET_PAIRING: b""}

AMBIENT_MAX = 16
# Pegel, den der Hardware-Knopf (links 3×) setzt und auf den das Gerät nach dem Einschalten fällt.
AMBIENT_BUTTON_LEVEL = 8
# Obergrenze der drei Lautstärkeregler. Aus den Mitschnitten nicht gesichert (höchster gesehener Wert: 0x14).
VOLUME_MAX = 32
IDLE_OFF_MAX_MINUTES = 30
# Nur mit diesem Schema funktioniert der Ambient-Knopf. Die App liest den Wert, schreibt ihn aber nie.
REQUIRED_BUTTON_SCHEME = 3
# Im Mitschnitt lief GAIA auf RFCOMM-Server-Channel 1 (DLCI 2).
RFCOMM_CHANNEL = 1

SOF = 0xFF
HEADER_SIZE = 8


def to_hex(data: bytes) -> str:
    return data.hex(" ")


@dataclass(frozen=True)
class GaiaFrame:
    vendor: int
    command: int
    payload: bytes = b""
    version: int = 3
    flags: int = 0

    def encode(self) -> bytes:
        if len(self.payload) > 0xFF:
            raise ValueError(f"Payload zu lang: {len(self.payload)}")
        header = bytes((SOF, self.version, self.flags, len(self.payload)))
        return header + self.vendor.to_bytes(2, "big") + self.command.to_bytes(2, "big") + self.payload

    def to_hex(self) -> str:
        return to_hex(self.encode())


class GaiaStreamParser:
    """Zerlegt den RFCOMM-Bytestrom in Frames.

    Ein Lesevorgang kann mehrere Frames oder nur einen Teil eines Frames liefern; die Payload
    darf selbst 0xFF enthalten (z. B. der Gerätename), deshalb wird strikt über das Längenfeld
    gegangen und nur zwischen Frames neu synchronisiert.
    """

    def __init__(self) -> None:
        self._buffer = bytearray()

    def feed(self, data: bytes) -> list[GaiaFrame]:
        buffer = self._buffer
        buffer += data
        frames: list[GaiaFrame] = []
        pos = 0
        length = len(buffer)
        while True:
            while pos < length and buffer[pos] != SOF:
                pos += 1
            if length - pos < HEADER_SIZE:
                break
            version = buffer[pos + 1]
            if version not in (1, 3):
                pos += 1
                continue
            flags = buffer[pos + 2]
            payload_length = buffer[pos + 3]
            total = HEADER_SIZE + payload_length + (flags & 1)
            if length - pos < total:
                break
            frames.append(GaiaFrame(
                vendor=int.from_bytes(buffer[pos + 4:pos + 6], "big"),
                command=int.from_bytes(buffer[pos + 6:pos + 8], "big"),
                payload=bytes(buffer[pos + HEADER_SIZE:pos + HEADER_SIZE + payload_length]),
                version=version,
                flags=flags,
            ))
            pos += total
        del buffer[:pos]
        return frames


# ---------------------------------------------------------------------------- Transport

class GaiaTransport(Protocol):
    """Byte-Transport unter GAIA: echtes RFCOMM oder das simulierte Demo-Gerät."""

    def open(self) -> None: ...

    def read(self) -> bytes:
        """Blockiert, bis Daten da sind. Liefert b"" am Ende des Stroms."""

    def write(self, data: bytes) -> None: ...

    def close(self) -> None:
        """Darf aus jedem Thread kommen und beendet ein blockierendes open() oder read()."""


class LinkError(enum.Enum):
    NO_ADAPTER = "no_adapter"
    BLUETOOTH_OFF = "bluetooth_off"
    NO_DEVICE = "no_device"
    CONNECT_FAILED = "connect_failed"
    HANDSHAKE_FAILED = "handshake_failed"
    # Handshake in Ordnung, aber die FiiO-Befehle bleiben unbeantwortet (hängender Feature-Handler).
    NOT_RESPONDING = "not_responding"
    LINK_LOST = "link_lost"


class LinkException(OSError):
    """Die Verbindung selbst ist weg oder kam nicht zustande."""

    def __init__(self, reason: LinkError, detail: str = "") -> None:
        super().__init__(f"{reason.name} {detail}".strip())
        self.reason = reason


class GaiaCommandException(Exception):
    """Das Gerät hat einen einzelnen Befehl abgelehnt oder nicht beantwortet; die Verbindung steht noch."""

    def __init__(self, command_id: int, timeout: bool) -> None:
        super().__init__("cc%02x %s" % (command_id, "ohne Antwort" if timeout else "abgelehnt"))
        self.command_id = command_id
        self.timeout = timeout


class RfcommTransport:
    """RFCOMM-Verbindung zum Steuerkanal über einen BlueZ-Socket.

    Verbinden und Lesen laufen über select() zusammen mit einer Weck-Pipe: close() aus einem
    anderen Thread beendet beides sofort, statt auf einen Bluetooth-Timeout zu warten.
    """

    CONNECT_TIMEOUT_S = 12.0
    BUSY_RETRIES = 8
    BUSY_DELAY_S = 0.5

    def __init__(self, address: str, channel: int = RFCOMM_CHANNEL) -> None:
        self.address = address
        self.channel = channel
        self._socket: socket.socket | None = None
        self._wake_r, self._wake_w = os.pipe()
        self._closed = False
        self._lock = threading.Lock()

    def open(self) -> None:
        # EBUSY kommt vom eigenen Kernel: Der RFCOMM-Kanal der gerade geschlossenen Verbindung
        # wird noch abgebaut. Das ist nach wenigen Zehntelsekunden vorbei.
        for attempt in range(self.BUSY_RETRIES):
            try:
                self._open_once()
                return
            except OSError as e:
                if isinstance(e, LinkException):
                    raise
                last = attempt == self.BUSY_RETRIES - 1
                if e.errno != errno.EBUSY or last or self._wait_closed(self.BUSY_DELAY_S):
                    self.close()
                    # ENETDOWN/ENODEV: kein eingeschalteter Adapter; alles andere: Gerät nicht erreichbar oder Kanal belegt.
                    reason = LinkError.BLUETOOTH_OFF if e.errno in (errno.ENETDOWN, errno.ENODEV, errno.EAFNOSUPPORT) else LinkError.CONNECT_FAILED
                    raise LinkException(reason, str(e)) from e

    def _wait_closed(self, seconds: float) -> bool:
        """Wartet; True, wenn inzwischen close() kam."""
        readable, _, _ = select.select([self._wake_r], [], [], seconds)
        return bool(readable) or self._closed

    def _open_once(self) -> None:
        try:
            sock = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM)
        except (OSError, AttributeError) as e:
            raise LinkException(LinkError.NO_ADAPTER, str(e)) from e
        with self._lock:
            if self._closed:
                sock.close()
                raise LinkException(LinkError.CONNECT_FAILED, "abgebrochen")
            self._socket = sock
        try:
            sock.setblocking(False)
            try:
                sock.connect((self.address, self.channel))
            except BlockingIOError:
                pass
            _, writable, _ = select.select([self._wake_r], [sock], [], self.CONNECT_TIMEOUT_S)
            if self._closed:
                raise LinkException(LinkError.CONNECT_FAILED, "abgebrochen")
            if not writable:
                raise LinkException(LinkError.CONNECT_FAILED, "Zeitüberschreitung")
            error = sock.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR)
            if error:
                raise OSError(error, os.strerror(error))
            sock.setblocking(True)
        except LinkException:
            self.close()
            raise
        except OSError:
            with self._lock:
                self._socket = None
            sock.close()
            raise

    def read(self) -> bytes:
        sock = self._socket
        if sock is None or self._closed:
            return b""
        try:
            readable, _, _ = select.select([sock, self._wake_r], [], [])
            if self._closed or sock not in readable:
                return b""
            return sock.recv(1024)
        except (OSError, ValueError):
            return b""

    def write(self, data: bytes) -> None:
        sock = self._socket
        if sock is None or self._closed:
            raise OSError("Verbindung geschlossen")
        sock.sendall(data)

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            sock, self._socket = self._socket, None
        try:
            os.write(self._wake_w, b"x")
        except OSError:
            pass
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            sock.close()

    def __del__(self) -> None:
        for fd in (self._wake_r, self._wake_w):
            try:
                os.close(fd)
            except OSError:
                pass


# ------------------------------------------------------------------------------- Client

class _Pending:
    def __init__(self, vendor: int, ok: int, error: int, is_complete: Callable[[bytes], bool]) -> None:
        self.vendor = vendor
        self.ok = ok
        self.error = error
        self.is_complete = is_complete
        self.data = bytearray()
        self.reply: bytes | None = None
        self.done = threading.Event()


class GaiaClient:
    """Request/Response über GAIA.

    Es läuft immer nur ein Request gleichzeitig; alles, was nicht zur offenen Anfrage passt, geht
    als Notification an `on_notification` (z. B. `cd25` nach einem Druck auf den Hardware-Knopf).
    Der Callback läuft im Lese-Thread.
    """

    def __init__(
        self,
        transport: GaiaTransport,
        trace: Callable[[str], None] = lambda line: None,
        on_notification: Callable[[GaiaFrame], None] = lambda frame: None,
    ) -> None:
        self._transport = transport
        self._trace = trace
        self._on_notification = on_notification
        self._parser = GaiaStreamParser()
        self._lock = threading.Lock()
        self._pending: _Pending | None = None
        self.closed = threading.Event()

    def open(self) -> None:
        """Baut die Verbindung auf, startet den Leser und macht den Init-Handshake."""
        try:
            self._transport.open()
        except LinkException:
            self.close()
            raise
        if self.closed.is_set():
            raise LinkException(LinkError.CONNECT_FAILED, "abgebrochen")
        threading.Thread(target=self._read_loop, name="gaia-reader", daemon=True).start()

        # Die FiiO-App eröffnet mit einem v1-Frame "Get API version"; das Gerät antwortet in v3.
        handshake = GaiaFrame(VENDOR_QTIL, 0x0005, version=1)
        try:
            reply = self._exchange(handshake, ok=0x8005, error=-1, timeout=3.0, is_complete=lambda data: True)
        except GaiaCommandException:
            reply = None
        if reply is None:
            self.close()
            raise LinkException(LinkError.HANDSHAKE_FAILED)

    def request(
        self,
        command_id: int,
        payload: bytes = b"",
        timeout: float = 1.5,
        is_complete: Callable[[bytes], bool] = lambda data: True,
    ) -> bytes:
        """Schickt `cc<command_id>` und liefert die Payload der Antwort `cd<command_id>`.

        `is_complete` ist für Antworten, die das Gerät auf mehrere Frames verteilt (Gerätename).
        Wirft GaiaCommandException, wenn das Gerät ablehnt oder nicht antwortet, und
        LinkException, wenn die Verbindung dabei abbricht.
        """
        check = ALLOWED.get(command_id)
        if check is None:
            raise ValueError("Befehl cc%02x steht nicht auf der Whitelist" % command_id)
        if not check(bytes(payload)):
            raise ValueError("cc%02x: Payload %s ist nicht erlaubt" % (command_id, to_hex(bytes(payload)) or "(leer)"))
        return self._send(command_id, bytes(payload), timeout, is_complete)

    def destructive(self, command_id: int, timeout: float = 2.0) -> bytes:
        """Ausschalten (cc09 03) oder Kopplung zurücksetzen (cc07). Nur auf ausdrücklichen Wunsch aufrufen."""
        if command_id not in DESTRUCTIVE:
            raise ValueError("cc%02x ist kein Aktionsbefehl" % command_id)
        return self._send(command_id, DESTRUCTIVE[command_id], timeout, lambda data: True)

    def ready_check(self, tries: int = 3, timeout: float = 1.0) -> bytes | None:
        """Antwortet der FiiO-Teil der Firmware? Der Handshake allein sagt das nicht.

        Fragt den Akku ab (harmlos) und liefert die Antwort, sonst None – dann darf nichts
        weiter gesendet werden.
        """
        for _ in range(tries):
            try:
                return self.request(GET_BATTERY, timeout=timeout)
            except GaiaCommandException as e:
                if not e.timeout:
                    return None
        return None

    def _send(self, command_id: int, payload: bytes, timeout: float, is_complete: Callable[[bytes], bool]) -> bytes:
        frame = GaiaFrame(VENDOR_FIIO, REQUEST | command_id, bytes(payload))
        ok = RESPONSE | command_id
        reply = self._exchange(frame, ok, ok | ERROR_BIT, timeout, is_complete)
        if reply is None:
            raise GaiaCommandException(command_id, timeout=True)
        return reply

    def _exchange(self, frame: GaiaFrame, ok: int, error: int, timeout: float, is_complete: Callable[[bytes], bool]) -> bytes | None:
        with self._lock:
            if self.closed.is_set():
                raise LinkException(LinkError.LINK_LOST)
            pending = _Pending(frame.vendor, ok, error, is_complete)
            self._pending = pending
            try:
                self._trace("OUT " + frame.to_hex())
                try:
                    self._transport.write(frame.encode())
                except OSError as e:
                    raise LinkException(LinkError.LINK_LOST, str(e)) from e
                if not pending.done.wait(timeout):
                    return None
                if pending.reply is None:
                    # Antwort war da, aber als Fehler (cd<id|0x80>) oder die Verbindung ist weg.
                    if self.closed.is_set():
                        raise LinkException(LinkError.LINK_LOST)
                    raise GaiaCommandException(ok & 0x7F, timeout=False)
                return pending.reply
            finally:
                self._pending = None

    def _read_loop(self) -> None:
        try:
            while True:
                data = self._transport.read()
                if not data:
                    break
                for frame in self._parser.feed(data):
                    self._trace("IN  " + frame.to_hex())
                    self._dispatch(frame)
        except OSError:
            pass  # Socket geschlossen oder Gerät außer Reichweite.
        finally:
            self.close()

    def _dispatch(self, frame: GaiaFrame) -> None:
        pending = self._pending
        if pending is not None and frame.vendor == pending.vendor and not pending.done.is_set():
            if frame.command == pending.ok:
                pending.data += frame.payload
                collected = bytes(pending.data)
                if pending.is_complete(collected):
                    pending.reply = collected
                    pending.done.set()
                return
            if frame.command == pending.error:
                pending.done.set()
                return
        self._on_notification(frame)

    def close(self) -> None:
        try:
            self._transport.close()
        except OSError:
            pass
        self.closed.set()
        pending = self._pending
        if pending is not None:
            pending.done.set()
