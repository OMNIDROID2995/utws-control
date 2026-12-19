"""Sprachen der Oberfläche.

Die Texte im Code sind deutsch und dienen zugleich als Schlüssel (msgid). Die übrigen Sprachen
liegen als gettext-Kataloge unter `data/locale`. Fehlt die Systemsprache, gilt Englisch.

`setup()` muss laufen, bevor die Oberfläche importiert wird: Dort stehen einige Texte auf
Modulebene, und GTK selbst liest die Sprache beim Start aus der Umgebung.
"""
from __future__ import annotations

import gettext as _gettext
import json
import locale
import os
from pathlib import Path

DOMAIN = "utws-control"
LOCALE_DIR = Path(__file__).resolve().parent / "data" / "locale"

# Reihenfolge = Reihenfolge in der Auswahl. Namen stehen immer in der jeweiligen Sprache.
LANGUAGES: dict[str, str] = {
    "de": "Deutsch",
    "en": "English",
    "zh": "简体中文",
    "hi": "हिन्दी",
    "es": "Español",
    "fr": "Français",
    "ar": "العربية",
    "bn": "বাংলা",
    "pt": "Português",
}
FALLBACK = "en"
SOURCE = "de"
# Sprachen, die das Komma als Dezimaltrennzeichen schreiben.
_COMMA = {"de", "es", "fr", "pt"}
# GTK und libadwaita führen ihre eigenen Kataloge unter Regionalcodes.
_TOOLKIT_LANGUAGE = {"zh": "zh_CN:zh", "pt": "pt_BR:pt"}
RIGHT_TO_LEFT = {"ar"}

active = "de"
decimal_comma = True
_catalog: _gettext.NullTranslations = _gettext.NullTranslations()
_system_environment: dict[str, str | None] | None = None


def available() -> dict[str, str]:
    """Die Sprachen, die diese Installation wirklich mitbringt: Deutsch und jede mit einem Katalog."""
    return {code: name for code, name in LANGUAGES.items()
            if code == SOURCE or (LOCALE_DIR / code / "LC_MESSAGES" / f"{DOMAIN}.mo").is_file()}


def system_language() -> str:
    """Die erste Sprache aus den Vorlieben des Systems, die es gibt – sonst Englisch (ohne dessen Katalog Deutsch)."""
    environment = _system_environment if _system_environment is not None else {k: os.environ.get(k) for k in ("LANGUAGE", "LC_ALL", "LC_MESSAGES", "LANG")}
    offered = available()
    wanted: list[str] = []
    if environment.get("LANGUAGE"):
        wanted += environment["LANGUAGE"].split(":")
    for key in ("LC_ALL", "LC_MESSAGES", "LANG"):
        if environment.get(key):
            wanted.append(environment[key])
            break
    for entry in wanted:
        code = entry.split(".")[0].split("@")[0].split("_")[0].lower()
        if code in offered:
            return code
        if code in ("c", "posix"):
            continue
    return FALLBACK if FALLBACK in offered else SOURCE


def setup(choice: str | None = None) -> str:
    """Stellt die Sprache ein: `choice` aus den Einstellungen oder None für die Systemsprache."""
    global active, decimal_comma, _catalog, _system_environment
    if _system_environment is None:
        # Merken, was das System wollte, bevor LANGUAGE überschrieben wird.
        _system_environment = {k: os.environ.get(k) for k in ("LANGUAGE", "LC_ALL", "LC_MESSAGES", "LANG")}
    offered = available()
    if choice not in offered:
        choice = None
    active = choice if choice is not None else system_language()
    decimal_comma = active in _COMMA
    if active == "de":
        _catalog = _gettext.NullTranslations()
    else:
        _catalog = _gettext.translation(DOMAIN, LOCALE_DIR, languages=[active], fallback=True)
    if choice is not None:
        # Damit auch GTK und libadwaita (Dateidialoge, Info-Fenster, Leserichtung) folgen.
        os.environ["LANGUAGE"] = _TOOLKIT_LANGUAGE.get(choice, choice)
    elif _system_environment.get("LANGUAGE"):
        os.environ["LANGUAGE"] = _system_environment["LANGUAGE"]
    else:
        os.environ.pop("LANGUAGE", None)
    try:
        locale.setlocale(locale.LC_ALL, "")
    except locale.Error:
        pass
    return active


def setup_from_settings(settings_file: Path) -> str:
    """Liest nur das Feld `language` aus der Einstellungsdatei (vor allem anderen beim Start)."""
    choice = None
    try:
        data = json.loads(settings_file.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("language"), str):
            choice = data["language"]
    except (OSError, ValueError):
        pass
    return setup(choice)


def _(text: str) -> str:
    return _catalog.gettext(text)


def ngettext(one: str, other: str, count: int) -> str:
    """Mehrzahlform passend zur Sprache; `%d` im Ergebnis wird durch die Zahl ersetzt."""
    return _catalog.ngettext(one, other, count).replace("%d", str(count))


def N_(text: str) -> str:
    """Markiert einen Text nur für die Übersetzung; übersetzt wird später mit `_()`."""
    return text


def decimal(value: float, digits: int = 1) -> str:
    """Zahl mit dem Dezimaltrennzeichen der Oberflächensprache (westliche Ziffern in allen Sprachen)."""
    text = f"%.{digits}f" % value
    return text.replace(".", ",") if decimal_comma else text
