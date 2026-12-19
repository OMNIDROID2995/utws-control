"""Zeitkurven für Animationen: alle bilden 0…1 auf 0…1 ab (spring schwingt dabei über)."""
from __future__ import annotations

import math


def seg(t: float, start: float, end: float) -> float:
    return max(0.0, min(1.0, (t - start) / (end - start)))


def out(x: float, power: int = 3) -> float:
    return 1 - (1 - x) ** power


def in_out(x: float) -> float:
    return 4 * x**3 if x < 0.5 else 1 - (2 - 2 * x) ** 3 / 2


def spring(x: float, frequency: float = 2.2, damping: float = 5.5) -> float:
    return 1 - math.exp(-damping * x) * math.cos(frequency * math.tau * x) if 0 < x < 1 else float(x >= 1)


def lerp(a: float, b: float, x: float) -> float:
    return a + (b - a) * x
