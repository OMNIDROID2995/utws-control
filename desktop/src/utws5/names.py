"""Lange Preset-Namen im Verstärker („NameExt2“, Abschnitt 14 des Reverse-Engineering-Dokuments).

Das Namensfeld eines User-Presets fasst acht Byte. Für längere Namen dient UserEq3 (Slot 2) als
Speicher: Sein Name ist die Kennung `NameExt2`, seine Bänder 0–4 verlängern den Namen von Slot 0,
die Bänder 5–9 den von Slot 1. Der Text wird dafür mit einem festen Wörterbuch auf höchstens
26 Byte gepackt; die Bandwerte, in denen die Bytes stecken, sind gültige EQ-Werte ohne Anhebung.

Bindend für alle Clients sind Wörterbuch, Decoder und Layout – siehe docs/PROTOCOL.md, Abschnitt 14.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Protocol

from . import gaia

MAGIC = b"NameExt2"
MAGIC_OLD = b"NameExt1"
MARK = 0x7F
HEAD = 7
BODY = 19
CAPACITY = HEAD + BODY
FIELD = gaia.PRESET_NAME_BYTES
_FIRST_PAIR = 112

# (gain in 0,1 dB, freq in Hz, Q × 100, Filtertyp) – so, wie cc18/cc19 sie führen.
RawBand = tuple[int, int, int, int]
EMPTY_BAND: RawBand = (0, 20, 25, 0)

_DICTIONARY_FILE = Path(__file__).resolve().parent / "data" / "nameext2_dict.json"
_dictionary: list[str] | None = None
_index: dict[str, int] | None = None
_longest = 0


def dictionary() -> list[str]:
    """Das eingefrorene Wörterbuch (11 077 Einträge); wird erst beim ersten langen Namen geladen."""
    global _dictionary, _index, _longest
    if _dictionary is None:
        _dictionary = json.loads(_DICTIONARY_FILE.read_text(encoding="utf-8"))
        _index = {word: i for i, word in enumerate(_dictionary)}
        _longest = max(len(word) for word in _dictionary)
    return _dictionary


# ------------------------------------------------------------------------------ Text-Codec

def decode(stream: bytes) -> str:
    """Bytestrom → Text. Wirft ValueError bei einem ungültigen Strom."""
    words = dictionary()
    out: list[str] = []
    i = 0
    try:
        while i < len(stream):
            b = stream[i]
            if 0x20 <= b <= 0x7E:
                out.append(chr(b))
                i += 1
            elif 1 <= b <= 4:
                chunk = stream[i + 1:i + 1 + b]
                if len(chunk) != b:
                    raise ValueError("abgeschnittenes Zeichen")
                out.append(chunk.decode("utf-8"))
                i += 1 + b
            elif 0x80 <= b <= 0xEF:
                out.append(words[b - 0x80])
                i += 1
            elif b >= 0xF0 or 0x05 <= b <= 0x1F:
                prefix = b - 0xF0 if b >= 0xF0 else 16 + b - 0x05
                x = stream[i + 1]
                if x == 0:
                    raise ValueError("ungültiges Token")
                out.append(words[_FIRST_PAIR + prefix * 255 + (x - 1)])
                i += 2
            else:
                raise ValueError("ungültiges Byte %02x" % b)
    except (IndexError, UnicodeDecodeError) as e:
        raise ValueError(str(e)) from e
    return "".join(out)


def encode(text: str) -> bytes:
    """Text → kürzester Bytestrom (dynamische Programmierung von hinten)."""
    dictionary()
    n = len(text)
    cost = [0] * (n + 1)
    step: list[tuple[int, bytes]] = [(1, b"")] * (n + 1)
    for i in range(n - 1, -1, -1):
        char = text[i]
        if char == "\0":
            raise ValueError("Nullzeichen ist nicht erlaubt")
        raw = char.encode("utf-8")
        literal = raw if 0x20 <= ord(char) <= 0x7E else bytes((len(raw),)) + raw
        cost[i] = len(literal) + cost[i + 1]
        step[i] = (1, literal)
        for length in range(1, min(_longest, n - i) + 1):
            j = _index.get(text[i:i + length])
            if j is None:
                continue
            if j < _FIRST_PAIR:
                token = bytes((0x80 + j,))
            else:
                prefix = (j - _FIRST_PAIR) // 255
                token = bytes((0xF0 + prefix if prefix < 16 else 0x05 + prefix - 16, 1 + (j - _FIRST_PAIR) % 255))
            if len(token) + cost[i + length] < cost[i]:
                cost[i] = len(token) + cost[i + length]
                step[i] = (length, token)
    out = bytearray()
    i = 0
    while i < n:
        length, token = step[i]
        out += token
        i += length
    return bytes(out)


def fit(text: str, capacity: int = CAPACITY) -> tuple[bytes, str]:
    """Kürzt vom Ende her (der Messaufbau fällt zuerst), bis der Strom passt → (Strom, gespeicherter Text)."""
    current = text
    while True:
        stream = encode(current)
        if len(stream) <= capacity:
            return stream, current
        current = current[:-1].rstrip(" -")


def is_plain(text: str) -> bool:
    """Passt der Name als Klartext ins eigene Namensfeld?"""
    raw = text.encode("utf-8")
    return 0 < len(raw) <= FIELD and raw[0] != MARK


def cut_plain(text: str) -> str:
    """Auf acht Byte UTF-8 kürzen, ohne ein Zeichen zu zerschneiden (für Geräte ohne Namensspeicher)."""
    out = ""
    for char in text:
        if len((out + char).encode("utf-8")) > FIELD:
            break
        out += char
    return out.rstrip() or out


def stored_text(text: str, extended: bool) -> str:
    """Was nach dem Speichern im Verstärker steht – für die Vorschau beim Eintippen."""
    text = clean(text)
    if not text:
        return ""
    if is_plain(text):
        return text
    if not extended:
        return cut_plain(text.lstrip("\x7f"))
    return fit(text)[1]


def clean(text: str) -> str:
    return " ".join(text.replace("\0", " ").split())


# -------------------------------------------------------------------- Bytes ↔ Bandwerte

def pack(body: bytes) -> list[RawBand]:
    """19 Byte → fünf Bänder zu je 31 Bit."""
    x = int.from_bytes(body.ljust(BODY, b"\0")[:BODY], "big")
    bands = []
    for i in range(5):
        c = (x >> (31 * (4 - i))) & 0x7FFFFFFF
        r = c & 0xFF
        bands.append((-(r % 121), 20 + (c >> 17), 25 + ((c >> 8) & 0x1FF), r // 121))
    return bands


def unpack(bands: list[RawBand]) -> bytes | None:
    """Fünf Bänder → Bytes bis zum ersten Nullbyte; None, wenn die Werte nicht ins Schema passen."""
    x = 0
    for gain, freq, q, kind in bands:
        r = kind * 121 - gain
        if not (20 <= freq <= 20 + 0x3FFF and 25 <= q <= 25 + 0x1FF and kind in (0, 1, 2) and -120 <= gain <= 0 and r <= 0xFF):
            return None
        x = (x << 31) | ((freq - 20) << 17) | ((q - 25) << 8) | r
    if x >> (8 * BODY):
        return None
    return x.to_bytes(BODY, "big").split(b"\0")[0]


def name_field(stream: bytes) -> bytes:
    """Namensfeld eines langen Namens: Marke 7F + die ersten sieben Byte des Stroms."""
    return (bytes((MARK,)) + stream[:HEAD]).ljust(FIELD, b"\0")


def needs_bands(stream: bytes) -> bool:
    return len(stream) >= HEAD


def _crc8(data: bytes) -> int:
    crc = 0
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = ((crc << 1) ^ 0x07) & 0xFF if crc & 0x80 else (crc << 1) & 0xFF
    return crc


def _unpack_old(head: bytes, bands: list[RawBand]) -> str | None:
    """NameExt1 (Vorgänger): nur noch lesen, für die Umstellung."""
    raw = bytearray()
    for _gain, freq, q, kind in bands:
        if not (20 <= freq <= 20 + 0x3FFF and 25 <= q <= 25 + 0x1FF and kind in (0, 1)):
            return None
        v = ((freq - 20) << 10) | ((q - 25) << 1) | kind
        raw += bytes((v >> 16, (v >> 8) & 0xFF, v & 0xFF))
    if raw[0] != _crc8(head):
        return None
    return (head + bytes(raw[1:]).split(b"\0")[0]).decode("utf-8", "replace")


# ------------------------------------------------------------------- Lesen und Schreiben

class NameIo(Protocol):
    """Zugriff auf den Verstärker; die Methoden liefern None bzw. False, wenn er nicht antwortet."""

    def read_name(self, slot: int) -> bytes | None: ...

    def read_band(self, slot: int, band: int) -> RawBand | None: ...

    def write_name(self, slot: int, field: bytes) -> bool: ...

    def write_band(self, slot: int, band: int, values: RawBand) -> bool: ...


@dataclass(frozen=True)
class SlotName:
    text: str
    # "plain": Klartext im Namensfeld · "long": gepackt · "unreadable": Marke gesetzt, aber nicht entschlüsselbar
    kind: str = "plain"


def scheme(io: NameIo) -> int | None:
    """2 = NameExt2 eingerichtet, 1 = altes NameExt1, 0 = nicht eingerichtet, None = keine Antwort."""
    head = io.read_name(gaia.NAME_STORE_SLOT)
    if head is None:
        return None
    return {MAGIC: 2, MAGIC_OLD: 1}.get(head, 0)


def _extension(io: NameIo, slot: int) -> list[RawBand] | None:
    bands = [io.read_band(gaia.NAME_STORE_SLOT, band) for band in range(slot * 5, slot * 5 + 5)]
    return None if any(b is None for b in bands) else bands


def read(io: NameIo, slot: int, version: int) -> SlotName | None:
    """Voller Name eines User-Slots (0 oder 1)."""
    head = io.read_name(slot)
    if head is None:
        return None
    plain = head.decode("utf-8", "replace")
    if version == 2 and head[:1] == bytes((MARK,)):
        stream = head[1:]
        if len(head) == FIELD:
            bands = _extension(io, slot)
            body = unpack(bands) if bands is not None else None
            if body is None:
                return SlotName(plain, "unreadable")
            stream += body
        try:
            return SlotName(decode(stream), "long")
        except ValueError:
            return SlotName(plain, "unreadable")
    if version == 1 and len(head) == FIELD:
        bands = _extension(io, slot)
        text = _unpack_old(head, bands) if bands is not None else None
        if text is not None:
            return SlotName(text, "long")
    return SlotName(plain, "plain")


def write(io: NameIo, slot: int, text: str, version: int) -> SlotName | None:
    """Schreibt den Namen und liest ihn zurück. Liefert, was danach im Verstärker steht – None bei Fehlschlag."""
    text = clean(text)
    if slot not in range(gaia.EQ_SLOTS) or not text:
        return None
    if is_plain(text) or version != 2:
        wanted = text if is_plain(text) else cut_plain(text.lstrip("\x7f"))
        if not wanted or not io.write_name(slot, wanted.encode("utf-8").ljust(FIELD, b"\0")):
            return None
    else:
        stream, wanted = fit(text)
        if not io.write_name(slot, name_field(stream)):
            return None
        if needs_bands(stream):
            for i, values in enumerate(pack(stream[HEAD:])):
                if not io.write_band(gaia.NAME_STORE_SLOT, slot * 5 + i, values):
                    return None
    stored = read(io, slot, version)
    if stored is None or stored.text != wanted:
        return None
    return stored


def initialize(io: NameIo) -> bool:
    """Richtet UserEq3 als Namensspeicher ein (überschreibt Name und alle zehn Bänder).

    Stehen dort noch lange Namen im alten Format NameExt1, werden sie vorher gelesen und danach
    im neuen Format geschrieben. Der Aufrufer stellt sicher, dass UserEq3 nicht das aktive Preset ist.
    """
    version = scheme(io)
    if version is None:
        return False
    if version == 2:
        return True
    keep: dict[int, str] = {}
    if version == 1:
        for slot in range(gaia.EQ_SLOTS):
            name = read(io, slot, 1)
            if name is not None and name.kind == "long":
                keep[slot] = name.text
    for band in range(gaia.EQ_BANDS):
        if not io.write_band(gaia.NAME_STORE_SLOT, band, EMPTY_BAND):
            return False
    if not io.write_name(gaia.NAME_STORE_SLOT, MAGIC):
        return False
    if scheme(io) != 2 or any(io.read_band(gaia.NAME_STORE_SLOT, band) != EMPTY_BAND for band in range(gaia.EQ_BANDS)):
        return False
    return all(write(io, slot, text, 2) is not None for slot, text in keep.items())
