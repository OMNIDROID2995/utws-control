"""Zugriff auf die AutoEq-Datenbank (github.com/jaakkopasanen/AutoEq).

Der Index mit allen vermessenen Kopfhörern wird einmal geladen und eine Woche lokal vorgehalten;
das eigentliche Profil ist die `ParametricEQ.txt` des Eintrags – zehn Filter, passend zu den
zehn Bändern.
"""
from __future__ import annotations

import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

BASE = "https://raw.githubusercontent.com/jaakkopasanen/AutoEq/master/results"
MAX_AGE_S = 7 * 24 * 60 * 60
_LINE = re.compile(r"^- \[(.+)]\(\./(.+)\) by (.+?)(?: on (.+))?$")


@dataclass(frozen=True)
class AutoEqEntry:
    name: str
    # Pfad unterhalb von `results/`, bereits URL-kodiert.
    path: str
    # Messquelle samt Messaufbau, z. B. "crinacle · 711".
    source: str

    @property
    def profile_name(self) -> str:
        """„<Modell> - <Messaufbau>“, z. B. „Truthear Hexa - 711 in-ear“.

        Der Messaufbau ist der zweite Pfadteil in AutoEq. In dieser Form ist der Name im
        Wörterbuch für lange Preset-Namen am kürzesten (siehe names.py).
        """
        parts = [urllib.parse.unquote(part) for part in self.path.split("/")]
        return f"{self.name} - {parts[1]}" if len(parts) >= 3 else self.name


def parse_index(text: str) -> list[AutoEqEntry]:
    entries = []
    for line in text.splitlines():
        match = _LINE.match(line.strip())
        if match:
            name, path, source, rig = match.groups()
            entries.append(AutoEqEntry(name, path, f"{source} · {rig}" if rig else source))
    return entries


class AutoEqRepository:
    """Alle Methoden blockieren (Netz) und gehören in einen Hintergrund-Thread."""

    def __init__(self, cache_dir: Path) -> None:
        self._cache = cache_dir / "autoeq-index.md"
        self._lock = threading.Lock()
        self._entries: list[AutoEqEntry] | None = None

    def search(self, query: str, limit: int = 80) -> list[AutoEqEntry]:
        tokens = query.lower().split()
        if not tokens:
            return []
        results = []
        for entry in self._index():
            haystack = entry.name.lower()
            if all(token in haystack for token in tokens):
                results.append(entry)
                if len(results) >= limit:
                    break
        return results

    def download(self, entry: AutoEqEntry) -> str:
        file = entry.path.rsplit("/", 1)[-1] + "%20ParametricEQ.txt"
        return _fetch(f"{BASE}/{entry.path}/{file}")

    def _index(self) -> list[AutoEqEntry]:
        with self._lock:
            if self._entries is None:
                self._entries = parse_index(self._index_text())
            return self._entries

    def _index_text(self) -> str:
        try:
            if time.time() - self._cache.stat().st_mtime < MAX_AGE_S:
                return self._cache.read_text(encoding="utf-8")
        except OSError:
            pass
        try:
            text = _fetch(f"{BASE}/INDEX.md")
        except OSError:
            # Offline: lieber ein alter Index als gar keiner.
            if self._cache.exists():
                return self._cache.read_text(encoding="utf-8")
            raise
        try:
            self._cache.parent.mkdir(parents=True, exist_ok=True)
            self._cache.write_text(text, encoding="utf-8")
        except OSError:
            pass
        return text


def _fetch(url: str) -> str:
    # Nur die Adresse der Datei geht raus; keine Angaben über Nutzer oder Gerät.
    request = urllib.request.Request(url, headers={"User-Agent": "peq-client"})
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            if response.status != 200:
                raise OSError(f"HTTP {response.status}")
            return response.read(4 * 1024 * 1024).decode("utf-8", errors="replace")
    except urllib.error.URLError as e:
        raise OSError(str(e)) from e
