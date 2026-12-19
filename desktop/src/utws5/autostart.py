"""Start beim Anmelden: ein Eintrag in ~/.config/autostart, wie ihn GNOME und andere Desktops lesen."""
from __future__ import annotations

import os
import shlex
import shutil
import sys
from pathlib import Path

from . import APP_ID, APP_NAME, PACKAGE


def _path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return Path(base) / "autostart" / f"{APP_ID}.desktop"


def launcher_command() -> str:
    """Der Befehl, mit dem diese Installation gestartet wird."""
    installed = shutil.which(PACKAGE)
    if installed:
        return installed
    # Aus dem Quellbaum gestartet.
    return " ".join(shlex.quote(part) for part in (sys.executable, os.path.abspath(sys.argv[0])))


def _entry() -> str | None:
    try:
        return _path().read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def is_enabled() -> bool:
    """Ob der Eintrag dieser App aktiv ist: Start beim Anmelden, ohne Fenster."""
    entry = _entry()
    return entry is not None and "--background" in entry


def has_foreign_entry() -> bool:
    """Ein Eintrag unter unserem Namen, der nicht von hier stammt (z. B. über GNOME Tweaks angelegt)
    und die App beim Anmelden mit Fenster startet."""
    entry = _entry()
    return entry is not None and "--background" not in entry


def set_enabled(enabled: bool) -> bool:
    """Liefert False, wenn der Eintrag nicht geschrieben werden konnte."""
    path = _path()
    try:
        if not enabled:
            path.unlink(missing_ok=True)
            return True
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            "[Desktop Entry]\n"
            "Type=Application\n"
            f"Name={APP_NAME}\n"
            f"Exec={launcher_command()} --background\n"
            f"Icon={APP_ID}\n"
            "Terminal=false\n"
            "X-GNOME-Autostart-enabled=true\n",
            encoding="utf-8",
        )
        return True
    except OSError:
        return False
