#!/usr/bin/env python3
"""Erzeugt Starter (.desktop) und Metadaten (.metainfo.xml) unter data/ – mit den Übersetzungen aus po/extra/.

    tools/build_metadata.py

Die unübersetzten Einträge sind englisch (so erwarten es Desktop- und AppStream-Spezifikation),
Deutsch und die übrigen Sprachen kommen als lokalisierte Einträge dazu. Fehlt eine Sprachdatei
unter po/extra/, wird diese Sprache ausgelassen; fehlt die englische, steht Deutsch als
unübersetzter Eintrag da.
"""
import json
import sys
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
import utws5  # noqa: E402

GERMAN = {
    "generic_name": "Steuerung für IEM-Verstärker",
    "comment": "Ambient-Modus, Equalizer, Codecs und Einstellungen des FiiO UTWS5",
    "keyword": "Kopfhörer",
}
# Regionalcodes, unter denen Desktop-Umgebungen die Einträge suchen.
LOCALES = {"zh": "zh_CN", "pt": "pt_BR"}
KEYWORDS = "FiiO;UTWS5;Equalizer;EQ;PEQ;AutoEq;Ambient;Bluetooth;Codec;LDAC;"

DESCRIPTION = {
    "en": (
        "An independent, unofficial control app for the FiiO UTWS5 (2025) true wireless amplifier. "
        "It talks to the device directly over Bluetooth and responds without delay.",
        (
            "Ambient mode on and off, level in 16 steps, restored after power-on",
            "Parametric equalizer with ten bands, a curve you can drag, the built-in presets, both user slots "
            "and a library with any number of profiles",
            "Import from the AutoEq database, Equalizer APO filter lists and GraphicEQ curves; export as text or profile file",
            "Profile library kept in sync with other UTWS Control apps on the local network",
            "Codec selection, DAC low-pass filter, balance, volumes, voice prompt language, status LEDs, auto power-off, "
            "battery level of both sides",
            "Bluetooth codec settings of this computer and the SBC-XQ bitrate fix for PipeWire and PulseAudio",
            "Tray icon and start at login",
        ),
    ),
    "de": (
        "Eigene, inoffizielle Steuer-App für den True-Wireless-Verstärker FiiO UTWS5 (2025). "
        "Sie spricht das Gerät direkt über Bluetooth an und reagiert ohne Wartezeit.",
        (
            "Ambient-Modus ein- und ausschalten, Pegel in 16 Stufen, Wiederherstellen nach dem Einschalten",
            "Parametrischer Equalizer mit zehn Bändern, Kurve zum Anfassen, den festen Presets, beiden Slots "
            "und einer Bibliothek mit beliebig vielen Profilen",
            "Import aus der AutoEq-Datenbank, aus Equalizer-APO-Filterlisten und GraphicEQ-Kurven; Export als Text oder Profildatei",
            "Abgleich der Bibliothek mit anderen UTWS-Control-Apps im lokalen Netz",
            "Codec-Auswahl, DAC-Tiefpassfilter, Balance, Lautstärken, Sprache der Ansagen, Status-LEDs, automatisches Ausschalten, "
            "Akkustand beider Seiten",
            "Bluetooth-Codec-Einstellungen dieses Rechners und der SBC-XQ-Fix für PipeWire und PulseAudio",
            "Symbol im Benachrichtigungsbereich und Start beim Anmelden",
        ),
    ),
}

# Neueste zuerst: Version, Datum, englischer und deutscher Text.
RELEASES = (
    ("0.2.1", "2026-12-19",
     "New start animation and the MIT license.",
     "Neue Startanimation und MIT-Lizenz."),
    ("0.2.0", "2026-12-19",
     "Built-in presets and two user slots with long names, profile library with network sync, codec selection, "
     "DAC filters, balance, voice prompt language, power off, reset pairing, button controls, nine interface languages, "
     "computer codec settings and the SBC-XQ fix.",
     "Feste Presets und zwei Slots mit langen Namen, Bibliothek mit Abgleich im Netz, Codec-Auswahl, DAC-Filter, Balance, "
     "Sprache der Ansagen, Ausschalten, Kopplung zurücksetzen, Tastenbelegung, neun Sprachen der Oberfläche, "
     "Codec-Einstellungen des Rechners und der SBC-XQ-Fix."),
    ("0.1.1", "2026-12-18",
     "Closing the window no longer quits the app: it keeps running in the system tray.",
     "Das Fenster zu schließen beendet die App nicht mehr: Sie läuft im Benachrichtigungsbereich weiter."),
    ("0.1.0", "2026-12-18", "First desktop release.", "Erste Desktop-Ausgabe."),
)


def translations() -> dict[str, dict]:
    """Sprachcode → Einträge; Englisch zuerst, dann Deutsch, dann der Rest in der Reihenfolge von LINGUAS."""
    result = {}
    codes = (ROOT / "po" / "LINGUAS").read_text().split()
    for code in ["en"] + ["de"] + [c for c in codes if c != "en"]:
        if code == "de":
            result[code] = GERMAN
            continue
        path = ROOT / "po" / "extra" / f"{code}.json"
        if not path.is_file():
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        entry = {key: " ".join(str(data[key]).split()) for key in ("generic_name", "comment", "keyword")}
        if not all(entry.values()) or any(c in "".join(entry.values()) for c in ";\n"):
            raise SystemExit(f"po/extra/{code}.json: Einträge fehlen oder enthalten ein Semikolon")
        result[code] = entry
    if "en" not in result:
        # Solange es keine englische Fassung gibt, ist Deutsch der unübersetzte Eintrag.
        result = {"en": GERMAN, **{code: entry for code, entry in result.items() if code != "de"}}
    return result


def desktop_file(texts: dict[str, dict]) -> str:
    english = texts["en"]
    lines = ["[Desktop Entry]", "Type=Application", f"Name={utws5.APP_NAME}", f"GenericName={english['generic_name']}"]
    lines += [f"GenericName[{LOCALES.get(code, code)}]={entry['generic_name']}" for code, entry in texts.items() if code != "en"]
    lines.append(f"Comment={english['comment']}")
    lines += [f"Comment[{LOCALES.get(code, code)}]={entry['comment']}" for code, entry in texts.items() if code != "en"]
    lines += [f"Exec={utws5.PACKAGE}", f"Icon={utws5.APP_ID}", "Terminal=false", "StartupNotify=true", "Categories=AudioVideo;Audio;GTK;"]
    lines.append(f"Keywords={KEYWORDS}{english['keyword']};")
    lines += [f"Keywords[{LOCALES.get(code, code)}]={KEYWORDS}{entry['keyword']};" for code, entry in texts.items() if code != "en"]
    return "\n".join(lines) + "\n"


def metainfo(texts: dict[str, dict]) -> str:
    out = ['<?xml version="1.0" encoding="UTF-8"?>', '<component type="desktop-application">',
           f"  <id>{utws5.APP_ID}</id>", f"  <name>{utws5.APP_NAME}</name>",
           f"  <summary>{escape(texts['en']['comment'])}</summary>"]
    for code, entry in texts.items():
        if code != "en":
            out.append(f'  <summary xml:lang="{LOCALES.get(code, code)}">{escape(entry["comment"])}</summary>')
    out += ["  <metadata_license>CC0-1.0</metadata_license>", "  <project_license>MIT</project_license>",
            '  <developer id="io.github.omnidroid2995">', "    <name>OMNIDROID2995</name>",
            "  </developer>", f'  <url type="homepage">{utws5.WEBSITE}</url>', f'  <url type="bugtracker">{utws5.WEBSITE}/issues</url>',
            "  <description>"]
    for code, (intro, items) in DESCRIPTION.items():
        lang = "" if code == "en" else f' xml:lang="{code}"'
        out.append(f"    <p{lang}>{escape(intro)}</p>")
    out.append("    <ul>")
    for index in range(len(DESCRIPTION["en"][1])):
        for code, (_intro, items) in DESCRIPTION.items():
            lang = "" if code == "en" else f' xml:lang="{code}"'
            out.append(f"      <li{lang}>{escape(items[index])}</li>")
    out += ["    </ul>", "  </description>", f'  <launchable type="desktop-id">{utws5.APP_ID}.desktop</launchable>',
            "  <provides>", f"    <binary>{utws5.PACKAGE}</binary>", "  </provides>", '  <content_rating type="oars-1.1"/>',
            "  <requires>", '    <display_length compare="ge">360</display_length>', "  </requires>",
            "  <supports>", "    <control>keyboard</control>", "    <control>pointing</control>", "    <control>touch</control>",
            "  </supports>", "  <releases>"]
    for version, date, english, german in RELEASES:
        out += [f'    <release version="{version}" date="{date}">', "      <description>",
                f"        <p>{escape(english)}</p>", f'        <p xml:lang="de">{escape(german)}</p>',
                "      </description>", "    </release>"]
    out += ["  </releases>", "</component>"]
    return "\n".join(out) + "\n"


def main() -> int:
    if RELEASES[0][0] != utws5.VERSION:
        raise SystemExit(f"RELEASES beginnt mit {RELEASES[0][0]}, die App hat Version {utws5.VERSION}")
    texts = translations()
    (ROOT / "data" / f"{utws5.APP_ID}.desktop").write_text(desktop_file(texts), encoding="utf-8")
    (ROOT / "data" / f"{utws5.APP_ID}.metainfo.xml").write_text(metainfo(texts), encoding="utf-8")
    print("Sprachen in Starter und Metadaten:", ", ".join(texts))
    return 0


if __name__ == "__main__":
    sys.exit(main())
