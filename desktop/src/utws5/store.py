"""Einstellungen und Profile als JSON-Dateien im Benutzerverzeichnis."""
from __future__ import annotations

import json
import os
import threading
from dataclasses import asdict, dataclass, fields, replace
from pathlib import Path
from typing import Callable, Generic, TypeVar

from . import PACKAGE, gaia
from .peq import PeqProfile

T = TypeVar("T")

Dispatch = Callable[[Callable[[], None]], None]


def run_directly(function: Callable[[], None]) -> None:
    function()


def config_dir() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return Path(base) / PACKAGE


def cache_dir() -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache")
    return Path(base) / PACKAGE


class Observable:
    """Ruft Zuhörer gebündelt über `dispatch` auf (in der App: im GTK-Hauptthread)."""

    def __init__(self, dispatch: Dispatch = run_directly) -> None:
        self._dispatch = dispatch
        self._listeners: list[Callable[[], None]] = []
        self._notify_lock = threading.Lock()
        self._notify_queued = False

    def subscribe(self, listener: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener) if listener in self._listeners else None

    def _notify(self) -> None:
        with self._notify_lock:
            if self._notify_queued:
                return
            self._notify_queued = True
        self._dispatch(self._emit)

    def _emit(self) -> None:
        with self._notify_lock:
            self._notify_queued = False
        for listener in list(self._listeners):
            listener()


class JsonStore(Observable, Generic[T]):
    """Ein Wert, der als JSON-Datei gehalten wird. Schreibt verzögert und atomar."""

    SAVE_DELAY_S = 0.4

    def __init__(
        self,
        path: Path | None,
        default: T,
        load: Callable[[object], T],
        dump: Callable[[T], object],
        dispatch: Dispatch = run_directly,
    ) -> None:
        super().__init__(dispatch)
        self._path = path
        self._dump = dump
        self._lock = threading.RLock()
        self._timer: threading.Timer | None = None
        self._value = default
        if path is not None:
            try:
                self._value = load(json.loads(path.read_text(encoding="utf-8")))
            except FileNotFoundError:
                pass
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                # Unlesbare Datei nicht stillschweigend überschreiben: zur Seite legen.
                try:
                    path.replace(path.with_suffix(path.suffix + ".defekt"))
                except OSError:
                    pass

    @property
    def value(self) -> T:
        return self._value

    def update(self, transform: Callable[[T], T]) -> T:
        with self._lock:
            new = transform(self._value)
            if new == self._value:
                return new
            self._value = new
            if self._path is not None:
                if self._timer is not None:
                    self._timer.cancel()
                self._timer = threading.Timer(self.SAVE_DELAY_S, self.flush)
                self._timer.daemon = True
                self._timer.start()
        self._notify()
        return new

    def flush(self) -> None:
        """Schreibt sofort, falls etwas aussteht (beim Beenden)."""
        with self._lock:
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None
            if self._path is None:
                return
            text = json.dumps(self._dump(self._value), ensure_ascii=False, indent=2)
            try:
                self._path.parent.mkdir(parents=True, exist_ok=True)
                temporary = self._path.with_suffix(self._path.suffix + ".tmp")
                temporary.write_text(text, encoding="utf-8")
                os.replace(temporary, self._path)
            except OSError:
                pass


@dataclass(frozen=True)
class Settings:
    device_address: str | None = None
    device_name: str | None = None

    # Wunschpegel 1..16; "aus" steckt in ambient_enabled.
    ambient_level: int = gaia.AMBIENT_BUTTON_LEVEL
    ambient_enabled: bool = True
    # Erst wenn Ambient einmal in der App angefasst wurde, überschreibt die App den Gerätezustand.
    ambient_configured: bool = False
    # Das Gerät vergisst den Pegel beim Ausschalten; nach jedem Verbinden neu setzen.
    auto_reapply: bool = True
    # Setzt der Hardware-Knopf den Standardpegel 8, auf den Wunschpegel nachschreiben.
    button_remap: bool = False

    # Fenster schließen beendet die App nicht: Sie läuft im Benachrichtigungsbereich weiter und die
    # Verbindung bleibt bestehen. (Hieß bis 0.1.0 `run_in_background` mit Voreinstellung aus – der
    # neue Name sorgt dafür, dass dieses alte, nie bewusst gewählte „aus“ nicht weiterwirkt.)
    keep_running_on_close: bool = True
    # „Sprachoptimiertes Profil halten“: leises Rauschen spielen, damit die Wiedergabekette aktiv
    # bleibt und das Durchhören so klingt wie während der Wiedergabe.
    keep_alive: bool = False

    # Welches Bibliotheksprofil in welchem User-Slot des Verstärkers steckt (UserEq1, UserEq2).
    slot0_profile_id: str | None = None
    slot1_profile_id: str | None = None

    # Sprache der Oberfläche; None = Systemsprache.
    language: str | None = None

    # Abgleich der Bibliothek mit anderen UTWS-Control-Apps im lokalen Netz.
    sync_enabled: bool = False
    sync_code: str | None = None
    client_id: str | None = None

    window_width: int = 1240
    window_height: int = 820
    window_maximized: bool = False

    def to_dict(self) -> dict:
        return asdict(self)

    @staticmethod
    def from_dict(data: object) -> "Settings":
        if not isinstance(data, dict):
            raise TypeError("settings")
        defaults = Settings()
        known = {}
        for f in fields(Settings):
            if f.name in data and (data[f.name] is None or isinstance(data[f.name], type(getattr(defaults, f.name)) if getattr(defaults, f.name) is not None else str)):
                known[f.name] = data[f.name]
        # Bis 0.1.x gab es ein „aktives Profil“, das in „Preset 1“ geschrieben wurde – das ist UserEq2.
        if "slot1_profile_id" not in data and isinstance(data.get("active_profile_id"), str):
            known["slot1_profile_id"] = data["active_profile_id"]
        return replace(defaults, **known)

    def slot_profile_id(self, slot: int) -> str | None:
        return self.slot0_profile_id if slot == 0 else self.slot1_profile_id


def settings_store(path: Path | None, dispatch: Dispatch = run_directly, default: Settings | None = None) -> JsonStore[Settings]:
    return JsonStore(path, default or Settings(), Settings.from_dict, Settings.to_dict, dispatch)


TOMBSTONE_DAYS = 180


@dataclass(frozen=True)
class Library:
    """Die in der App gespeicherten Profile samt Löschvermerken (für den Abgleich zwischen Geräten)."""

    profiles: tuple[PeqProfile, ...] = ()
    # Profil-ID → Zeitpunkt der Löschung in Millisekunden.
    deleted: tuple[tuple[str, int], ...] = ()

    def find(self, profile_id: str | None) -> PeqProfile | None:
        return next((p for p in self.profiles if p.id == profile_id), None)

    def to_dict(self) -> dict:
        return {"profiles": [p.to_dict() for p in self.profiles], "deleted": dict(self.deleted)}

    @staticmethod
    def from_dict(data: object) -> "Library":
        profiles = tuple(PeqProfile.from_dict(item).normalized() for item in data["profiles"])
        deleted = data.get("deleted") or {}
        return Library(profiles, tuple(sorted((str(k), int(v)) for k, v in deleted.items())))


def profile_store(path: Path | None, dispatch: Dispatch = run_directly) -> JsonStore[Library]:
    return JsonStore(path, Library(), Library.from_dict, Library.to_dict, dispatch)
