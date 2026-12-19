"""EQ-Datenmodell, Frequenzgang der Filter und die Byte-Kodierung der Bänder."""
from __future__ import annotations

import enum
import math
import time
import uuid
from dataclasses import dataclass, field, replace

from . import gaia


class FilterType(enum.IntEnum):
    """Filtertypen, die der UTWS5 kennt. Der Wert entspricht dem Filter-Byte in cc18/cc19."""

    PEAK = 0
    LOW_SHELF = 1
    HIGH_SHELF = 2


GAIN_MAX = 12.0
FREQ_MIN = 20
FREQ_MAX = 20000
# Untergrenze aus dem Mitschnitt (0,25); die Obergrenze ist die der FiiO-App und am UTWS5 noch nicht gegengeprüft.
Q_MIN = 0.25
Q_MAX = 8.0

ISO_FREQUENCIES = (31, 62, 125, 250, 500, 1000, 2000, 4000, 8000, 16000)


def _round(value: float) -> int:
    """Kaufmännisch runden, wie die Android-App (Pythons round() rundet zur geraden Zahl)."""
    return math.floor(value + 0.5)


def _clamp(value, low, high):
    return max(low, min(high, value))


@dataclass(frozen=True)
class PeqBand:
    type: FilterType = FilterType.PEAK
    freq: int = 1000
    gain: float = 0.0
    q: float = 1.41

    def normalized(self) -> "PeqBand":
        """Auf Geräteauflösung und -grenzen gebracht: 0,1 dB, 1 Hz, Q in Hundertsteln."""
        return PeqBand(
            type=FilterType(self.type),
            freq=int(_clamp(_round(self.freq), FREQ_MIN, FREQ_MAX)),
            gain=_round(_clamp(self.gain, -GAIN_MAX, GAIN_MAX) * 10) / 10,
            q=_round(_clamp(self.q, Q_MIN, Q_MAX) * 100) / 100,
        )

    def to_dict(self) -> dict:
        return {"type": FilterType(self.type).name, "freq": int(self.freq), "gain": self.gain, "q": self.q}

    @staticmethod
    def from_dict(data: dict) -> "PeqBand":
        return PeqBand(
            type=FilterType[data.get("type", "PEAK")],
            freq=int(data.get("freq", 1000)),
            gain=float(data.get("gain", 0.0)),
            q=float(data.get("q", 1.41)),
        )


def default_bands() -> tuple[PeqBand, ...]:
    return tuple(PeqBand(freq=f) for f in ISO_FREQUENCIES)


def new_id() -> str:
    return str(uuid.uuid4())


@dataclass(frozen=True)
class PeqProfile:
    name: str
    id: str = field(default_factory=new_id)
    # Master-Gain des Geräts in dB (cc2b).
    preamp: float = 0.0
    bands: tuple[PeqBand, ...] = field(default_factory=default_bands)
    # Herkunft, z. B. "AutoEq · oratory1990". Nur zur Anzeige.
    source: str | None = None
    # Letzte inhaltliche Änderung in Millisekunden seit 1970; entscheidet beim Abgleich zwischen
    # Geräten, welche Fassung gilt. 0 = unbekannt (Profile aus älteren Versionen).
    modified: int = 0

    def normalized(self) -> "PeqProfile":
        bands = tuple(b.normalized() for b in self.bands) + default_bands()
        return replace(
            self,
            preamp=_round(_clamp(self.preamp, -GAIN_MAX, GAIN_MAX) * 10) / 10,
            bands=bands[:gaia.EQ_BANDS],
        )

    @property
    def is_flat(self) -> bool:
        return self.preamp == 0 and all(b.gain == 0 for b in self.bands)

    def same_curve(self, other: "PeqProfile") -> bool:
        """Gleiche Bänder und gleicher Master-Gain (in Geräteauflösung); der Name zählt nicht."""
        a, b = self.normalized(), other.normalized()
        return a.bands == b.bands and a.preamp == b.preamp

    def touched(self, now_ms: int | None = None) -> "PeqProfile":
        """Mit neuem Änderungsstempel – immer später als der bisherige."""
        now = int(time.time() * 1000) if now_ms is None else now_ms
        return replace(self, modified=max(now, self.modified + 1))

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "preamp": self.preamp,
            "bands": [b.to_dict() for b in self.bands],
            "source": self.source,
            "modified": self.modified,
        }

    @staticmethod
    def from_dict(data: dict) -> "PeqProfile":
        name = data["name"]
        if not isinstance(name, str):
            raise TypeError("name")
        bands = data.get("bands")
        source = data.get("source")
        return PeqProfile(
            name=name,
            id=str(data.get("id") or new_id()),
            preamp=float(data.get("preamp", 0.0)),
            bands=tuple(PeqBand.from_dict(b) for b in bands) if bands is not None else default_bands(),
            source=source if isinstance(source, str) else None,
            modified=int(data.get("modified") or 0),
        )


# ------------------------------------------------------------------------- Frequenzgang

SAMPLE_RATE = 48000.0


def band_gain_at(band: PeqBand, hz: float) -> float:
    """Verstärkung eines Bandes bei `hz` in dB, nach dem RBJ-Audio-EQ-Cookbook.

    Dient nur der Kurve in der App; gerechnet wird im DSP des Geräts.
    """
    if band.gain == 0:
        return 0.0
    a = 10.0 ** (band.gain / 40.0)
    w0 = 2 * math.pi * band.freq / SAMPLE_RATE
    cos_w0 = math.cos(w0)
    alpha = math.sin(w0) / (2 * band.q)
    sq = 2 * math.sqrt(a) * alpha

    if band.type == FilterType.PEAK:
        b0, b1, b2 = 1 + alpha * a, -2 * cos_w0, 1 - alpha * a
        a0, a1, a2 = 1 + alpha / a, -2 * cos_w0, 1 - alpha / a
    elif band.type == FilterType.LOW_SHELF:
        b0 = a * ((a + 1) - (a - 1) * cos_w0 + sq)
        b1 = 2 * a * ((a - 1) - (a + 1) * cos_w0)
        b2 = a * ((a + 1) - (a - 1) * cos_w0 - sq)
        a0 = (a + 1) + (a - 1) * cos_w0 + sq
        a1 = -2 * ((a - 1) + (a + 1) * cos_w0)
        a2 = (a + 1) + (a - 1) * cos_w0 - sq
    else:
        b0 = a * ((a + 1) + (a - 1) * cos_w0 + sq)
        b1 = -2 * a * ((a - 1) + (a + 1) * cos_w0)
        b2 = a * ((a + 1) + (a - 1) * cos_w0 - sq)
        a0 = (a + 1) - (a - 1) * cos_w0 + sq
        a1 = 2 * ((a - 1) - (a + 1) * cos_w0)
        a2 = (a + 1) - (a - 1) * cos_w0 - sq

    w = 2 * math.pi * hz / SAMPLE_RATE
    c1 = math.cos(w)
    c2 = math.cos(2 * w)
    num = b0 * b0 + b1 * b1 + b2 * b2 + 2 * (b0 * b1 + b1 * b2) * c1 + 2 * b0 * b2 * c2
    den = a0 * a0 + a1 * a1 + a2 * a2 + 2 * (a0 * a1 + a1 * a2) * c1 + 2 * a0 * a2 * c2
    return 10 * math.log10(num / den)


def gain_at(bands, hz: float) -> float:
    """Summe aller Bänder bei `hz` in dB, ohne Preamp."""
    return sum(band_gain_at(b, hz) for b in bands)


def log_frequencies(count: int) -> list[float]:
    """`count` logarithmisch verteilte Frequenzen von 20 Hz bis 20 kHz."""
    return [20.0 * 1000.0 ** (i / (count - 1.0)) for i in range(count)]


def peak_gain(bands) -> float:
    """Höchster Punkt der Summenkurve in dB (ohne Preamp)."""
    return max(gain_at(bands, hz) for hz in log_frequencies(200))


# ---------------------------------------------------------------------------- Byte-Codec
#
# Band-Payload von cc18 (SET) und cd19 (GET-Antwort), 9 Byte:
#   <preset> <band> <gain:int16 BE, 0,1 dB> <freq:uint16 BE, Hz> <q:uint16 BE, ×100> <filter>

def encode_band(preset: int, index: int, band: PeqBand) -> bytes:
    b = band.normalized()
    return (
        bytes((preset, index))
        + _round(b.gain * 10).to_bytes(2, "big", signed=True)
        + b.freq.to_bytes(2, "big")
        + _round(b.q * 100).to_bytes(2, "big")
        + bytes((int(b.type),))
    )


def decode_band(payload: bytes) -> tuple[int, PeqBand] | None:
    """Liefert Bandindex und Band, oder None bei unerwartetem Format."""
    if len(payload) < 9:
        return None
    try:
        kind = FilterType(payload[8])
    except ValueError:
        return None
    band = PeqBand(
        type=kind,
        gain=int.from_bytes(payload[2:4], "big", signed=True) / 10,
        freq=int.from_bytes(payload[4:6], "big"),
        q=int.from_bytes(payload[6:8], "big") / 100,
    )
    return payload[1], band


def encode_master_gain(preset: int, db: float) -> bytes:
    """Master-Gain für cc2b: `<preset> <int16 BE, 0,1 dB>`."""
    return bytes((preset,)) + _round(db * 10).to_bytes(2, "big", signed=True)


def decode_master_gain(payload: bytes) -> float | None:
    """Antwort auf cc2c; je nach Firmware mit oder ohne vorangestelltes Preset-Byte."""
    if len(payload) >= 3:
        return int.from_bytes(payload[1:3], "big", signed=True) / 10
    if len(payload) == 2:
        return int.from_bytes(payload[0:2], "big", signed=True) / 10
    return None


def decode_raw_band(payload: bytes) -> tuple[int, int, int, int] | None:
    """cc19-Antwort ohne Umrechnung: (gain in 0,1 dB, freq, Q × 100, Filtertyp) – für den Namensspeicher."""
    if len(payload) < 9:
        return None
    return (int.from_bytes(payload[2:4], "big", signed=True), int.from_bytes(payload[4:6], "big"),
            int.from_bytes(payload[6:8], "big"), payload[8])


def encode_raw_band(slot: int, index: int, values: tuple[int, int, int, int]) -> bytes:
    gain, freq, q, kind = values
    return bytes((slot, index)) + gain.to_bytes(2, "big", signed=True) + freq.to_bytes(2, "big") + q.to_bytes(2, "big") + bytes((kind,))
