"""Import und Export von EQ-Profilen.

Gelesen werden:
 - Equalizer-APO-Parametrik (`Preamp:` / `Filter n: ON PK Fc … Hz Gain … dB Q …`) – das Format von
   AutoEq (`ParametricEQ.txt`, `FixedBandEQ.txt`), Crinacles Graph-Tool, squig.link, Peace und REW
 - GraphicEQ-Zeilen (`GraphicEQ: 20 -1.2; 21 -1.3; …`) wie in AutoEqs `GraphicEQ.txt` für Wavelet
 - das eigene JSON-Format mit einem oder mehreren Profilen – dasselbe wie in der Android-App,
   Profile lassen sich also zwischen Telefon und Rechner austauschen.
"""
from __future__ import annotations

import enum
import json
import math
import re
from dataclasses import dataclass, replace

from . import gaia, peq
from .peq import FilterType, PeqBand, PeqProfile

FORMAT = "utws5-peq"


# Hinweise, die beim Import angefallen sind. Die Oberfläche übersetzt sie in Text.

@dataclass(frozen=True)
class TooManyFilters:
    """Mehr Filter als Bänder; `dropped` mit der kleinsten Wirkung wurden weggelassen."""
    total: int
    dropped: int


@dataclass(frozen=True)
class UnsupportedFilters:
    """Filtertypen, die das Gerät nicht kann (Hoch-/Tiefpass, Notch …)."""
    types: tuple[str, ...]


@dataclass(frozen=True)
class Clamped:
    """Werte lagen außerhalb der Gerätegrenzen und wurden begrenzt."""
    count: int


@dataclass(frozen=True)
class FittedFromGraphicEq:
    """GraphicEQ-Kurve wurde auf 10 feste Bänder angenähert."""
    max_error_db: float


@dataclass(frozen=True)
class ImportResult:
    profiles: tuple[PeqProfile, ...]
    notes: tuple = ()


class ImportError_(Exception):
    class Reason(enum.Enum):
        EMPTY = "empty"
        NO_FILTERS = "no_filters"
        BAD_JSON = "bad_json"

    def __init__(self, reason: "ImportError_.Reason") -> None:
        super().__init__(reason.name)
        self.reason = reason


_NUM = r"-?\d+(?:[.,]\d+)?"
_PREAMP = re.compile(rf"preamp\s*:\s*({_NUM})\s*dB", re.IGNORECASE)
_FILTER = re.compile(
    r"filter\s*\d*\s*:\s*(ON|OFF)\s+([A-Z]+)(?:\s+\d+(?:[.,]\d+)?\s*dB)?\s+Fc\s+(\d[\d.,]*)\s*Hz"
    rf"(?:\s+Gain\s+({_NUM})\s*dB)?(?:\s+Q\s+(\d+(?:[.,]\d+)?))?",
    re.IGNORECASE,
)
_GRAPHIC = re.compile(r"GraphicEQ\s*:\s*(.+)", re.IGNORECASE)
_THOUSANDS = re.compile(r"^\d{1,3}(,\d{3})+(\.\d+)?$")

_TYPES = {
    "PK": FilterType.PEAK, "PEQ": FilterType.PEAK, "PEAK": FilterType.PEAK, "MODAL": FilterType.PEAK,
    "LS": FilterType.LOW_SHELF, "LSC": FilterType.LOW_SHELF, "LSQ": FilterType.LOW_SHELF,
    "HS": FilterType.HIGH_SHELF, "HSC": FilterType.HIGH_SHELF, "HSQ": FilterType.HIGH_SHELF,
}


def _number(text: str) -> float:
    # "1,788" (REW, Tausendertrenner) vs. "0,7" (Dezimalkomma)
    cleaned = text.replace(",", "") if _THOUSANDS.match(text) else text.replace(",", ".")
    return float(cleaned)


def parse(text: str, fallback_name: str, source: str | None = None) -> ImportResult:
    trimmed = text.strip().removeprefix("\ufeff").strip()
    if not trimmed:
        raise ImportError_(ImportError_.Reason.EMPTY)
    if trimmed[0] in "{[":
        return _parse_json(trimmed)
    if _FILTER.search(trimmed):
        return _parse_parametric(trimmed, fallback_name, source)
    if _GRAPHIC.search(trimmed):
        return _parse_graphic(trimmed, fallback_name, source)
    raise ImportError_(ImportError_.Reason.NO_FILTERS)


def _parse_json(text: str) -> ImportResult:
    try:
        element = json.loads(text)
        if isinstance(element, list):
            raw = element
        elif isinstance(element, dict):
            raw = element["profiles"] if "profiles" in element else [element]
        else:
            raw = []
        profiles = [PeqProfile.from_dict(item) for item in raw]
    except (ValueError, KeyError, TypeError, AttributeError):
        raise ImportError_(ImportError_.Reason.BAD_JSON) from None
    if not profiles:
        raise ImportError_(ImportError_.Reason.NO_FILTERS)
    # Neue IDs, damit ein Re-Import nichts Vorhandenes überschreibt.
    return ImportResult(tuple(replace(p.normalized(), id=peq.new_id()) for p in profiles))


def _parse_parametric(text: str, name: str, source: str | None) -> ImportResult:
    notes: list = []
    unsupported: list[str] = []
    bands: list[PeqBand] = []

    for match in _FILTER.finditer(text):
        state, raw_type, fc, gain, q = match.groups()
        if state.upper() == "OFF":
            continue
        kind = _TYPES.get(raw_type.upper())
        if kind is None:
            if raw_type.upper() not in unsupported:
                unsupported.append(raw_type.upper())
            continue
        if not gain:
            continue
        default_q = 1.41 if kind == FilterType.PEAK else 0.71
        bands.append(PeqBand(type=kind, freq=peq._round(_number(fc)), gain=_number(gain), q=_number(q) if q else default_q))

    if not bands:
        raise ImportError_(ImportError_.Reason.NO_FILTERS)
    if unsupported:
        notes.append(UnsupportedFilters(tuple(unsupported)))

    kept = bands
    if len(bands) > gaia.EQ_BANDS:
        # Die Filter mit der größten Wirkung behalten, ursprüngliche Reihenfolge wahren.
        order = sorted(range(len(bands)), key=lambda i: -abs(bands[i].gain))
        strongest = set(order[:gaia.EQ_BANDS])
        kept = [b for i, b in enumerate(bands) if i in strongest]
        notes.append(TooManyFilters(len(bands), len(bands) - len(kept)))

    found = _PREAMP.search(text)
    preamp = _number(found.group(1)) if found else 0.0
    normalized = [b.normalized() for b in kept]
    clamped = sum(
        1 for raw, fixed in zip(kept, normalized)
        if abs(raw.gain - fixed.gain) > 0.05 or raw.freq != fixed.freq or abs(raw.q - fixed.q) > 0.005
    )
    if abs(preamp) > peq.GAIN_MAX:
        clamped += 1
    if clamped:
        notes.append(Clamped(clamped))

    # Leere Plätze mit neutralen Bändern auf noch freien Standardfrequenzen auffüllen.
    used = {b.freq for b in normalized}
    filler = [b for b in peq.default_bands() if b.freq not in used]
    full = tuple((normalized + filler)[:gaia.EQ_BANDS])

    profile = PeqProfile(name=name, preamp=preamp, bands=full, source=source).normalized()
    return ImportResult((profile,), tuple(notes))


def _parse_graphic(text: str, name: str, source: str | None) -> ImportResult:
    points: list[tuple[float, float]] = []
    for pair in _GRAPHIC.search(text).group(1).split(";"):
        parts = pair.split()
        if len(parts) != 2:
            continue
        try:
            f, g = float(parts[0].replace(",", ".")), float(parts[1].replace(",", "."))
        except ValueError:
            continue
        if f > 0:
            points.append((f, g))
    points.sort()
    if len(points) < 2:
        raise ImportError_(ImportError_.Reason.NO_FILTERS)
    profile, error = fit_graphic_eq(points, name, source)
    return ImportResult((profile,), (FittedFromGraphicEq(error),))


def fit_graphic_eq(points: list[tuple[float, float]], name: str, source: str | None) -> tuple[PeqProfile, float]:
    """Nähert eine GraphicEQ-Kurve mit den zehn Bändern des Geräts an.

    Feste Oktav-Mittenfrequenzen, Q 1,41, nur die Gains werden iterativ angepasst. Der Mittelwert
    der Kurve wandert in den Preamp. Das ist bewusst simpel; ein ParametricEQ-Export derselben
    Quelle ist immer genauer.
    """
    def target(hz: float) -> float:
        if hz <= points[0][0]:
            return points[0][1]
        if hz >= points[-1][0]:
            return points[-1][1]
        i = next(i for i, p in enumerate(points) if p[0] >= hz)
        (f0, g0), (f1, g1) = points[i - 1], points[i]
        if f1 == f0:
            return g1
        return g0 + (g1 - g0) * math.log(hz / f0) / math.log(f1 / f0)

    grid = peq.log_frequencies(96)
    offset = max(-peq.GAIN_MAX, min(peq.GAIN_MAX, sum(target(hz) for hz in grid) / len(grid)))
    bands = list(peq.default_bands())

    for _ in range(40):
        for i, band in enumerate(bands):
            error = (target(band.freq) - offset) - peq.gain_at(bands, band.freq)
            bands[i] = replace(band, gain=max(-peq.GAIN_MAX, min(peq.GAIN_MAX, band.gain + 0.6 * error)))

    profile = PeqProfile(name=name, preamp=offset, bands=tuple(bands), source=source).normalized()
    max_error = max(abs(target(hz) - profile.preamp - peq.gain_at(profile.bands, hz)) for hz in grid)
    return profile, max_error


# ------------------------------------------------------------------------------- Export

_TYPE_CODES = {FilterType.PEAK: "PK", FilterType.LOW_SHELF: "LSC", FilterType.HIGH_SHELF: "HSC"}


def to_parametric_text(profile: PeqProfile) -> str:
    """Equalizer-APO-Text, lesbar von AutoEq-kompatiblen Tools, Peace, EasyEffects usw."""
    lines = ["Preamp: %.1f dB" % profile.preamp]
    for index, band in enumerate(profile.bands):
        lines.append("Filter %d: ON %s Fc %d Hz Gain %.1f dB Q %.2f" % (index + 1, _TYPE_CODES[band.type], band.freq, band.gain, band.q))
    return "\n".join(lines) + "\n"


def to_json(profiles) -> str:
    document = {"format": FORMAT, "version": 1, "profiles": [p.to_dict() for p in profiles]}
    return json.dumps(document, ensure_ascii=False, indent=4) + "\n"


def file_name(name: str, extension: str) -> str:
    """Dateiname ohne Zeichen, die Dateisysteme nicht mögen."""
    cleaned = re.sub(r'[\\/:*?"<>|]', "_", name).strip() or "profil"
    return f"{cleaned}.{extension}"


def clean_import_name(file_name_: str, fallback: str) -> str:
    """„Moondrop Blessing 2 ParametricEQ.txt“ → „Moondrop Blessing 2“."""
    stem = file_name_.rsplit(".", 1)[0] if "." in file_name_ else file_name_
    for suffix in (" ParametricEQ", " FixedBandEQ", " GraphicEQ"):
        stem = stem.removesuffix(suffix)
    return stem.strip() or fallback
