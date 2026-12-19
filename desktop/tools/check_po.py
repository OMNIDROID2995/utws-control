#!/usr/bin/env python3
"""Prüft die Sprachdateien po/<sprache>.po gegen po/utws-control.pot.

    tools/check_po.py [sprache …]

Geprüft wird: jeder Text übersetzt, nichts „fuzzy“, dieselben Platzhalter wie im deutschen Text
({name}, %d, %s, %(x)d), Zeilenumbrüche erhalten, Auslassungspunkte am Ende erhalten, richtige
Zahl der Pluralformen, keine verwaisten Einträge. Eigennamen und Fachwörter, die nicht übersetzt
werden, müssen unverändert vorkommen.
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "po"
PLACEHOLDER = re.compile(r"\{[a-z_0-9]*\}|%\([a-z_0-9]+\)[ds]|%[ds]")
# Was in jeder Sprache genau so stehen bleibt, wenn es im deutschen Text vorkommt.
KEEP = ("UTWS Control", "FiiO", "UTWS5", "AutoEq", "LDAC", "LHDC", "aptX", "AAC", "SBC-XQ", "SBC", "PipeWire", "WirePlumber",
        "PulseAudio", "AK4332", "UserEq3", "NameExt2", "GAIA", "kbit/s", "kHz", "dB", "Bluetooth", "avahi-daemon", "pacman",
        "Sharp", "Slow", "K7PQ2-XM4WD", "GraphicEQ", "ParametricEQ", "JSON")
# In diesen Sprachen ist die eigene Schreibung üblich.
LOCAL = {"zh": {"Bluetooth": "蓝牙"}, "hi": {"Bluetooth": "ब्लूटूथ"}, "ar": {"Bluetooth": "بلوتوث"}, "bn": {"Bluetooth": "ব্লুটুথ"}}
NPLURALS = {"en": 2, "zh": 1, "hi": 2, "es": 2, "fr": 2, "ar": 6, "bn": 2, "pt": 2}


def unquote(text: str) -> str:
    return bytes(text[1:-1], "utf-8").decode("unicode_escape").encode("latin-1").decode("utf-8")


def parse(path: Path) -> list[dict]:
    """Liest eine po/pot-Datei in Einträge {msgid, plural, msgstr: [..], fuzzy, obsolete}."""
    entries, entry, field = [], None, None
    for raw in path.read_text(encoding="utf-8").splitlines() + [""]:
        line = raw.strip()
        if not line:
            if entry is not None and "msgid" in entry:
                entries.append(entry)
            entry, field = None, None
            continue
        if entry is None:
            entry = {"msgstr": {}, "fuzzy": False, "obsolete": False, "plural": None}
        if line.startswith("#~"):
            entry["obsolete"] = True
            continue
        if line.startswith("#,") and "fuzzy" in line:
            entry["fuzzy"] = True
            continue
        if line.startswith("#"):
            continue
        match = re.match(r"(msgid_plural|msgid|msgstr(?:\[(\d+)\])?)\s+(\".*\")$", line)
        if match:
            key, index, value = match.group(1), match.group(2), unquote(match.group(3))
            if key == "msgid":
                entry["msgid"], field = value, ("msgid", None)
            elif key == "msgid_plural":
                entry["plural"], field = value, ("plural", None)
            else:
                entry["msgstr"][int(index or 0)] = value
                field = ("msgstr", int(index or 0))
        elif line.startswith('"') and field is not None:
            if field[0] == "msgstr":
                entry["msgstr"][field[1]] += unquote(line)
            else:
                entry[field[0]] += unquote(line)
    return entries


def check(language: str, template: list[dict]) -> list[str]:
    problems = []
    path = ROOT / f"{language}.po"
    if not path.is_file():
        return [f"{path.name} fehlt"]
    entries = {e["msgid"]: e for e in parse(path) if not e["obsolete"]}
    header = entries.get("", {}).get("msgstr", {}).get(0, "")
    if f"Language: {language}" not in header:
        problems.append("Kopf: „Language“ fehlt oder falsch")
    if f"nplurals={NPLURALS[language]};" not in header:
        problems.append(f"Kopf: Plural-Forms muss nplurals={NPLURALS[language]} haben")
    wanted = {e["msgid"] for e in template}
    for extra in sorted(set(entries) - wanted - {""}):
        problems.append(f"nicht (mehr) im Quelltext: {extra[:60]!r}")
    for source in template:
        msgid = source["msgid"]
        if not msgid:
            continue
        short = msgid[:60]
        entry = entries.get(msgid)
        if entry is None:
            problems.append(f"fehlt: {short!r}")
            continue
        if entry["fuzzy"]:
            problems.append(f"fuzzy: {short!r}")
        count = NPLURALS[language] if source["plural"] is not None else 1
        texts = [entry["msgstr"].get(i, "") for i in range(count)]
        if len(entry["msgstr"]) != count:
            problems.append(f"{len(entry['msgstr'])} statt {count} Formen: {short!r}")
        for index, text in enumerate(texts):
            if not text.strip():
                problems.append(f"leer (Form {index}): {short!r}")
                continue
            reference = source["plural"] if source["plural"] is not None else msgid
            expected = sorted(PLACEHOLDER.findall(reference))
            found = sorted(PLACEHOLDER.findall(text))
            # Sprachen mit einer eigenen Form für „eins“/„null“ dürfen die Zahl dort ausschreiben.
            optional = source["plural"] is not None and expected == ["%d"] and found == []
            if found != expected and not optional:
                problems.append(f"Platzhalter {found} statt {expected}: {short!r}")
            if text.count("\n") != reference.count("\n"):
                problems.append(f"Zeilenumbrüche weichen ab: {short!r}")
            if reference.rstrip().endswith("…") != text.rstrip().endswith("…"):
                problems.append(f"Auslassungspunkte am Ende weichen ab: {short!r}")
            if (reference != reference.strip()) != (text != text.strip()):
                problems.append(f"Leerraum am Rand weicht ab: {short!r}")
            for word in KEEP:
                if word in reference and word not in text and LOCAL.get(language, {}).get(word, word) not in text:
                    problems.append(f"„{word}“ fehlt: {short!r}")
            if "..." in text:
                problems.append(f"drei Punkte statt „…“: {short!r}")
    return problems


def main() -> int:
    template = parse(ROOT / "utws-control.pot")
    languages = sys.argv[1:] or (ROOT / "LINGUAS").read_text().split()
    failed = False
    for language in languages:
        problems = check(language, template)
        print(f"{language}: " + ("in Ordnung" if not problems else f"{len(problems)} Probleme"))
        for problem in problems:
            print("   ", problem)
        failed = failed or bool(problems)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
