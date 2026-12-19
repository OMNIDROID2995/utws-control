"""Zahlen und Einheiten für die Anzeige, mit dem Dezimaltrennzeichen der Oberflächensprache."""
from __future__ import annotations

from .. import gaia, i18n
from ..i18n import _
from ..peq import FilterType

FILTER_NAMES = {FilterType.PEAK: "Peak", FilterType.LOW_SHELF: "Low Shelf", FilterType.HIGH_SHELF: "High Shelf"}
FILTER_SHORT = {FilterType.PEAK: "PK", FilterType.LOW_SHELF: "LS", FilterType.HIGH_SHELF: "HS"}


def decimal(value: float, digits: int = 1) -> str:
    return i18n.decimal(value, digits)


def left_to_right(text: str) -> str:
    """Hält Vorzeichen und Prozentzeichen auch in arabischem Text an ihrem Platz – sonst stünde dort „3.0+“."""
    return f"\u2066{text}\u2069" if i18n.active in i18n.RIGHT_TO_LEFT else text


def gain(db: float, unit: bool = True) -> str:
    text = ("%+.1f" % (0.0 if abs(db) < 0.05 else db)).replace("-", "−")
    if i18n.decimal_comma:
        text = text.replace(".", ",")
    return left_to_right(text + " dB" if unit else text)


def frequency(hz: int) -> str:
    if hz >= 1000:
        if hz % 1000 == 0:
            return f"{hz // 1000} kHz"
        return decimal(hz / 1000, 1 if hz % 100 == 0 else 2) + " kHz"
    return f"{hz} Hz"


def frequency_short(hz: int) -> str:
    """Für die schmalen Bandspalten: „1,5k“ statt „1,5 kHz“."""
    if hz >= 1000:
        if hz % 1000 == 0:
            return f"{hz // 1000}k"
        return decimal(hz / 1000, 1 if hz % 100 == 0 else 2) + "k"
    return str(hz)


def q(value: float) -> str:
    return decimal(value, 2)


def percent(value: int | None) -> str:
    return "–" if value is None else left_to_right(f"{value} %")


def minutes(value: int) -> str:
    return _("Nie") if value == 0 else _("{minutes} min").format(minutes=value)


def balance(value: int) -> str:
    """„L +3 dB“, „Mitte“, „R +3 dB“ – die Balance hebt immer eine Seite an."""
    if value == 0:
        return _("Mitte")
    return ("L" if value < 0 else "R") + f" +{abs(value)} dB"


def codec(value: int | None) -> str:
    """Name des gerade ausgehandelten A2DP-Codecs (cc2a)."""
    if value is None:
        return "–"
    if value == 0:
        return _("Keine Wiedergabe")
    return gaia.ACTIVE_CODECS.get(value) or _("Unbekannt (0x{code})").format(code="%02x" % value)


def frequency_step(hz: int) -> int:
    if hz < 100:
        return 1
    if hz < 1000:
        return 5
    if hz < 10000:
        return 50
    return 100


def snap_frequency(hz: float) -> int:
    """Frequenzen beim Ziehen auf griffige Werte runden: 1 Hz unter 100, dann 5, 50, 100."""
    step = frequency_step(int(hz + 0.5))
    return int(hz / step + 0.5) * step
