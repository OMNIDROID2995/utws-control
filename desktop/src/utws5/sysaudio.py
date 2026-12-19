"""Bluetooth-Audio des Rechners: Audiosystem erkennen, Codec lesen/umschalten, dauerhafte
Einstellungen (WirePlumber) und die höhere SBC-XQ-Bitrate – unter PipeWire als Neubau des Codecs
(SBC-XQ-Fix), unter PulseAudio als Zeile im Startskript.

Kennt kein GTK. Alle Funktionen, die Programme starten, blockieren kurz und gehören in einen
Hintergrund-Thread. Zum Testen lassen sich der Programmstarter (`run`), die Prozessliste und alle
Pfade übergeben.

Belegt an PipeWire 1.6.12 / WirePlumber 0.5.19 (Arch):
  * `pactl send-message /card/<karte>/bluez list-codecs | get-codec | switch-codec "<name>"`
    (pipewire-pulse: module-protocol-pulse/message-handler.c; bei PulseAudio ≥ 15 dieselbe
    Schnittstelle, dort sind die Namen Texte wie "sbc", bei PipeWire Nummern wie "8").
  * `bluez5.a2dp.ldac.quality`, `bluez5.a2dp.aac.bitratemode` (Geräteeigenschaften),
    `bluez5.enable-sbc-xq`, `bluez5.default.rate` (Eigenschaften des Monitors): pipewire-props(7)
    und /usr/share/doc/wireplumber/examples/wireplumber.conf.d/bluetooth.conf.
"""
from __future__ import annotations

import enum
import glob
import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable

# ----------------------------------------------------------------------------- Programme

Run = Callable[[list[str]], "tuple[int, str]"]


def run_command(command: list[str], timeout: float = 6.0) -> tuple[int, str]:
    """Startet ein Programm und liefert (Exit-Code, Ausgabe). Fehlt es, ist der Code 127."""
    environment = dict(os.environ, LC_ALL="C")
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=timeout, env=environment, errors="replace")
    except FileNotFoundError:
        return 127, ""
    except (subprocess.TimeoutExpired, OSError):
        return 124, ""
    return result.returncode, result.stdout


def running_processes() -> set[str]:
    """Namen der Prozesse des angemeldeten Benutzers (wie in /proc/<pid>/comm, max. 15 Zeichen)."""
    names: set[str] = set()
    uid = os.getuid()
    try:
        entries = os.listdir("/proc")
    except OSError:
        return names
    for entry in entries:
        if not entry.isdigit():
            continue
        try:
            if os.stat(f"/proc/{entry}").st_uid != uid:
                continue
            with open(f"/proc/{entry}/comm", encoding="utf-8", errors="replace") as file:
                names.add(file.read().strip())
        except OSError:
            continue
    return names


# ------------------------------------------------------------------------------ Erkennung

PIPEWIRE = "pipewire"
PULSEAUDIO = "pulseaudio"
WIREPLUMBER = "wireplumber"
MEDIA_SESSION = "pipewire-media-session"


@dataclass(frozen=True)
class AudioStack:
    # "pipewire", "pulseaudio" oder None (kein Audiosystem gefunden).
    server: str | None = None
    server_version: str | None = None
    # Die PulseAudio-Schnittstelle antwortet (pipewire-pulse oder PulseAudio selbst); nur dann geht pactl.
    pulse_interface: bool = False
    # "wireplumber", "pipewire-media-session" oder None.
    session_manager: str | None = None
    session_manager_version: str | None = None

    @property
    def can_switch_codec(self) -> bool:
        return self.pulse_interface

    @property
    def settings_problem(self) -> str | None:
        """Warum sich nichts dauerhaft einstellen lässt – oder None, wenn es geht.

        Rückgabe ist ein Kürzel: "no-audio", "pulseaudio", "media-session", "no-session-manager",
        "old-wireplumber".
        """
        if self.server is None:
            return "no-audio"
        if self.server == PULSEAUDIO:
            return "pulseaudio"
        if self.session_manager == MEDIA_SESSION:
            return "media-session"
        if self.session_manager != WIREPLUMBER:
            return "no-session-manager"
        if self.session_manager_version is not None and version_tuple(self.session_manager_version) < (0, 5):
            return "old-wireplumber"
        return None


def version_tuple(text: str) -> tuple[int, ...]:
    return tuple(int(part) for part in re.findall(r"\d+", text)[:3])


_ON_PIPEWIRE = re.compile(r"on PipeWire ([0-9][0-9A-Za-z.\-]*)")
_VERSION = re.compile(r"(\d+\.\d+(?:\.\d+)?)")


def detect_stack(run: Run = run_command, processes: Callable[[], set[str]] = running_processes) -> AudioStack:
    names = processes()
    server = version = None
    pulse_interface = False

    code, output = run(["pactl", "info"])
    if code == 0:
        info = dict(line.split(": ", 1) for line in output.splitlines() if ": " in line)
        server_name = info.get("Server Name", "")
        match = _ON_PIPEWIRE.search(server_name)
        if match:
            server, version, pulse_interface = PIPEWIRE, match.group(1), True
        elif server_name:
            found = _VERSION.search(info.get("Server Version", ""))
            server, version, pulse_interface = PULSEAUDIO, found.group(1) if found else None, True
    if server is None:
        if "pipewire" in names:
            server = PIPEWIRE
            code, output = run(["pipewire", "--version"])
            found = _VERSION.search(output.split("libpipewire", 1)[-1]) if code == 0 else None
            version = found.group(1) if found else None
        elif "pulseaudio" in names:
            server = PULSEAUDIO

    manager = manager_version = None
    if server == PIPEWIRE:
        if "wireplumber" in names:
            manager = WIREPLUMBER
            code, output = run(["wireplumber", "--version"])
            found = _VERSION.search(output.split("libwireplumber", 1)[-1]) if code == 0 else None
            manager_version = found.group(1) if found else None
        elif any(name.startswith("pipewire-media-") for name in names):
            manager = MEDIA_SESSION
    return AudioStack(server, version, pulse_interface, manager, manager_version)


# -------------------------------------------------------------------------- Karte und Codec

def card_name(address: str) -> str:
    """Name der Bluetooth-Karte, wie ihn PipeWire und PulseAudio bilden."""
    return "bluez_card." + address.upper().replace(":", "_")


@dataclass(frozen=True)
class Codec:
    # Bezeichner für switch_codec(): bei PipeWire eine Nummer ("8"), bei PulseAudio ein Name ("ldac").
    name: str
    description: str


@dataclass(frozen=True)
class CardInfo:
    name: str
    active_profile: str | None = None
    profile_description: str | None = None
    codecs: tuple[Codec, ...] = ()
    active_codec: str | None = None
    # Format des Ausgabegeräts, z. B. "s16le 2ch 48000Hz" – so, wie es das Audiosystem meldet.
    sample_spec: str | None = None
    # Eigenschaften der Karte; darin stehen die wirksamen Werte wie `bluez5.a2dp.ldac.quality`.
    properties: dict = field(default_factory=dict)

    @property
    def is_a2dp(self) -> bool:
        return bool(self.active_profile) and self.active_profile.startswith("a2dp")

    @property
    def active_codec_description(self) -> str | None:
        return next((c.description for c in self.codecs if c.name == self.active_codec), None)


def _parse_json(text: str):
    try:
        return json.loads(text)
    except ValueError:
        return None


def parse_cards_json(text: str, wanted: str) -> CardInfo | None:
    """Sucht die Karte in der Ausgabe von `pactl -f json list cards`."""
    cards = _parse_json(text)
    if not isinstance(cards, list):
        return None
    for card in cards:
        if not isinstance(card, dict) or card.get("name") != wanted:
            continue
        profiles = card.get("profiles") if isinstance(card.get("profiles"), dict) else {}
        active = card.get("active_profile")
        active = active if isinstance(active, str) else None
        description = profiles.get(active, {}).get("description") if active else None
        properties = card.get("properties") if isinstance(card.get("properties"), dict) else {}
        return CardInfo(name=wanted, active_profile=active, profile_description=description,
                        properties={str(k): str(v) for k, v in properties.items()})
    return None


_TEXT_PROPERTY = re.compile(r'^\s+([\w.\-]+) = "(.*)"$')


def parse_cards_text(text: str, wanted: str) -> CardInfo | None:
    """Dasselbe für `pactl list cards` ohne JSON (pactl vor Version 16)."""
    block: list[str] | None = None
    for line in text.splitlines():
        if line.startswith("Card #"):
            if block is not None:
                break
            continue
        stripped = line.strip()
        if stripped.startswith("Name: "):
            block = [] if stripped[6:] == wanted else None
        elif block is not None:
            block.append(line)
    if block is None:
        return None
    active = None
    descriptions: dict[str, str] = {}
    properties: dict[str, str] = {}
    for line in block:
        stripped = line.strip()
        if stripped == "Ports:":
            break  # darunter stehen Eigenschaften der Anschlüsse, nicht der Karte
        match = _TEXT_PROPERTY.match(line)
        if stripped.startswith("Active Profile: "):
            active = stripped[16:]
        elif match:
            properties[match.group(1)] = match.group(2)
        elif ": " in stripped and "(" in stripped and "sinks:" in stripped:
            # "a2dp-sink: High Fidelity Playback (A2DP Sink, codec LDAC) (sinks: 1, sources: 0, …)"
            name, rest = stripped.split(": ", 1)
            descriptions[name] = rest.rsplit(" (sinks:", 1)[0]
    return CardInfo(name=wanted, active_profile=active, profile_description=descriptions.get(active or ""), properties=properties)


def parse_codecs(text: str) -> tuple[Codec, ...]:
    """Antwort auf `list-codecs`: [{"name": "8", "description": "LDAC"}, …]."""
    data = _parse_json(text.strip())
    if not isinstance(data, list):
        return ()
    codecs = []
    for item in data:
        if isinstance(item, dict) and isinstance(item.get("name"), (str, int)):
            name = str(item["name"])
            codecs.append(Codec(name, str(item.get("description") or name)))
    return tuple(codecs)


def parse_active_codec(text: str) -> str | None:
    """Antwort auf `get-codec`: "8" (als JSON-Text) oder null."""
    data = _parse_json(text.strip())
    return str(data) if isinstance(data, (str, int)) and not isinstance(data, bool) else None


def parse_sink_spec(text: str, card: str) -> str | None:
    """Format des Ausgabegeräts der Karte aus `pactl -f json list sinks`."""
    sinks = _parse_json(text)
    if not isinstance(sinks, list):
        return None
    for sink in sinks:
        if isinstance(sink, dict) and isinstance(sink.get("properties"), dict) and sink["properties"].get("device.name") == card:
            spec = sink.get("sample_specification")
            return spec if isinstance(spec, str) else None
    return None


_SPEC = re.compile(r"^(\w+?)(\d+)?(le|be)? (\d+)ch (\d+)Hz$")


def describe_sample_spec(spec: str | None) -> tuple[int, int | None, int] | None:
    """"s16le 2ch 48000Hz" → (48000, 16, 2). Bittiefe None bei Gleitkomma- oder unbekanntem Format."""
    match = _SPEC.match(spec or "")
    if not match:
        return None
    kind, bits, _endian, channels, rate = match.groups()
    return int(rate), int(bits) if bits and kind == "s" else None, int(channels)


def read_card(address: str, run: Run = run_command) -> CardInfo | None:
    """Liest die Bluetooth-Karte des Geräts. None: nicht als Audiogerät an diesem Rechner."""
    name = card_name(address)
    code, output = run(["pactl", "-f", "json", "list", "cards"])
    card = parse_cards_json(output, name) if code == 0 else None
    if card is None:
        code, output = run(["pactl", "list", "cards"])
        card = parse_cards_text(output, name) if code == 0 else None
    if card is None:
        return None
    handler = f"/card/{name}/bluez"
    code, output = run(["pactl", "send-message", handler, "list-codecs"])
    codecs = parse_codecs(output) if code == 0 else ()
    code, output = run(["pactl", "send-message", handler, "get-codec"])
    active = parse_active_codec(output) if code == 0 else None
    code, output = run(["pactl", "-f", "json", "list", "sinks"])
    spec = parse_sink_spec(output, name) if code == 0 else None
    return CardInfo(card.name, card.active_profile, card.profile_description, codecs, active, spec, card.properties)


def switch_codec(address: str, codec: str, run: Run = run_command) -> bool:
    """Schaltet den A2DP-Codec der Karte um. `codec` ist `Codec.name` aus read_card()."""
    code, _output = run(["pactl", "send-message", f"/card/{card_name(address)}/bluez", "switch-codec", json.dumps(str(codec))])
    return code == 0


# ---------------------------------------------------------------- Dauerhafte Einstellungen

LDAC_QUALITIES = ("auto", "hq", "sq", "mq")
AAC_BITRATE_MODES = (0, 1, 2, 3, 4, 5)
DEFAULT_RATES = (44100, 48000, 88200, 96000)

KEY_LDAC = "bluez5.a2dp.ldac.quality"
KEY_AAC = "bluez5.a2dp.aac.bitratemode"
KEY_SBC_XQ = "bluez5.enable-sbc-xq"
KEY_RATE = "bluez5.default.rate"

DROPIN_NAME = "90-utws-control-bluetooth.conf"
_STATE_PREFIX = "# utws-control: "


@dataclass(frozen=True)
class BluetoothSettings:
    """None heißt jeweils: nichts festlegen, es gilt die Voreinstellung des Systems."""

    # Für das gewählte Gerät.
    ldac_quality: str | None = None
    aac_bitratemode: int | None = None
    # Für alle Bluetooth-Geräte an diesem Rechner.
    sbc_xq: bool | None = None
    default_rate: int | None = None

    def cleaned(self) -> "BluetoothSettings":
        return BluetoothSettings(
            ldac_quality=self.ldac_quality if self.ldac_quality in LDAC_QUALITIES else None,
            aac_bitratemode=self.aac_bitratemode if self.aac_bitratemode in AAC_BITRATE_MODES and not isinstance(self.aac_bitratemode, bool) else None,
            sbc_xq=self.sbc_xq if isinstance(self.sbc_xq, bool) else None,
            default_rate=self.default_rate if self.default_rate in DEFAULT_RATES and not isinstance(self.default_rate, bool) else None,
        )

    @property
    def is_empty(self) -> bool:
        return self == BluetoothSettings()

    @property
    def has_device_keys(self) -> bool:
        return self.ldac_quality is not None or self.aac_bitratemode is not None


def wireplumber_config_dir(config_home: Path | None = None) -> Path:
    base = config_home or Path(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"))
    return base / "wireplumber" / "wireplumber.conf.d"


_ADDRESS = re.compile(r"^[0-9A-F]{2}(:[0-9A-F]{2}){5}$")


def render_dropin(settings: BluetoothSettings, address: str | None) -> str:
    """Der Inhalt der Drop-in-Datei (WirePlumber ≥ 0.5). Enthält nur, was festgelegt ist."""
    settings = settings.cleaned()
    address = address.upper() if address and _ADDRESS.match(address.upper()) else None
    state = {"address": address, "ldac_quality": settings.ldac_quality, "aac_bitratemode": settings.aac_bitratemode,
             "sbc_xq": settings.sbc_xq, "default_rate": settings.default_rate}
    lines = [
        "# Von UTWS Control geschrieben (Seite „Audio“). Die App überschreibt diese Datei;",
        "# eigene Einstellungen bitte in eine andere Datei in diesem Ordner legen.",
        _STATE_PREFIX + json.dumps(state, sort_keys=True),
    ]
    monitor = []
    if settings.sbc_xq is not None:
        monitor.append(f"  {KEY_SBC_XQ} = {'true' if settings.sbc_xq else 'false'}")
    if settings.default_rate is not None:
        monitor.append(f"  {KEY_RATE} = {settings.default_rate}")
    if monitor:
        lines += ["", "monitor.bluez.properties = {", *monitor, "}"]
    device = []
    if settings.ldac_quality is not None:
        device.append(f'        {KEY_LDAC} = "{settings.ldac_quality}"')
    if settings.aac_bitratemode is not None:
        device.append(f"        {KEY_AAC} = {settings.aac_bitratemode}")
    if device and address:
        lines += [
            "",
            "monitor.bluez.rules = [",
            "  {",
            f'    matches = [ {{ device.name = "{card_name(address)}" }} ]',
            "    actions = {",
            "      update-props = {",
            *device,
            "      }",
            "    }",
            "  }",
            "]",
        ]
    return "\n".join(lines) + "\n"


class SettingsFile:
    """Die eigene Drop-in-Datei im WirePlumber-Ordner des Benutzers."""

    def __init__(self, directory: Path | None = None) -> None:
        self.directory = directory or wireplumber_config_dir()
        self.path = self.directory / DROPIN_NAME

    def exists(self) -> bool:
        return self.path.is_file()

    def read(self) -> tuple[BluetoothSettings, str | None]:
        """Liefert (Einstellungen, Adresse des Geräts, für das die Geräte-Schlüssel gelten)."""
        try:
            text = self.path.read_text(encoding="utf-8")
        except OSError:
            return BluetoothSettings(), None
        for line in text.splitlines():
            if line.startswith(_STATE_PREFIX):
                data = _parse_json(line[len(_STATE_PREFIX):])
                if isinstance(data, dict):
                    address = data.get("address")
                    settings = BluetoothSettings(data.get("ldac_quality"), data.get("aac_bitratemode"), data.get("sbc_xq"), data.get("default_rate")).cleaned()
                    return settings, address if isinstance(address, str) else None
        return BluetoothSettings(), None

    def write(self, settings: BluetoothSettings, address: str | None) -> bool:
        """Schreibt die Datei; sind keine Werte festgelegt, wird sie entfernt. False bei Schreibfehler."""
        settings = settings.cleaned()
        if settings.is_empty:
            return self.remove()
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_suffix(".conf.tmp")
            temporary.write_text(render_dropin(settings, address), encoding="utf-8")
            os.replace(temporary, self.path)
            return True
        except OSError:
            return False

    def remove(self) -> bool:
        try:
            self.path.unlink(missing_ok=True)
            return True
        except OSError:
            return False

    def other_files_setting(self, keys: Iterable[str], extra_directories: Iterable[Path] = ()) -> dict[str, list[str]]:
        """Andere Konfigurationsdateien, in denen dieselben Schlüssel stehen (Schlüssel → Dateinamen).

        Spätere Dateinamen überstimmen frühere; unsere Datei beginnt mit 90, steht also meist hinten.
        """
        found: dict[str, list[str]] = {}
        for directory in (self.directory, *extra_directories):
            try:
                files = sorted(p for p in directory.iterdir() if p.suffix == ".conf" and p != self.path)
            except OSError:
                continue
            for file in files:
                try:
                    lines = [line.split("#", 1)[0] for line in file.read_text(encoding="utf-8", errors="replace").splitlines()]
                except OSError:
                    continue
                active = "\n".join(lines)
                for key in keys:
                    if key in active and file.name not in found.setdefault(key, []):
                        found[key].append(file.name)
        return {key: names for key, names in found.items() if names}

    def changed_since(self, moment: float | None) -> bool:
        """Ob Datei oder Ordner nach `moment` (Unix-Zeit) geändert wurden – dann fehlt noch ein Neustart."""
        if moment is None:
            return False
        latest = 0.0
        for path in (self.path, self.directory):
            try:
                latest = max(latest, path.stat().st_mtime)
            except OSError:
                pass
        return latest > moment


SYSTEM_CONFIG_DIRECTORIES = (Path("/etc/wireplumber/wireplumber.conf.d"), Path("/usr/share/wireplumber/wireplumber.conf.d"))


def process_start_time(name: str) -> float | None:
    """Startzeit (Unix-Zeit) des ältesten eigenen Prozesses mit diesem Namen; None, wenn keiner läuft."""
    uid = os.getuid()
    best: float | None = None
    try:
        entries = os.listdir("/proc")
        with open("/proc/stat", encoding="ascii") as file:
            boot = next(float(line.split()[1]) for line in file if line.startswith("btime"))
        ticks = os.sysconf("SC_CLK_TCK")
    except (OSError, ValueError, StopIteration):
        return None
    for entry in entries:
        if not entry.isdigit():
            continue
        try:
            if os.stat(f"/proc/{entry}").st_uid != uid:
                continue
            with open(f"/proc/{entry}/comm", encoding="utf-8", errors="replace") as file:
                if file.read().strip() != name[:15]:
                    continue
            with open(f"/proc/{entry}/stat", encoding="utf-8", errors="replace") as file:
                # Feld 22 (Startzeit in Ticks seit dem Booten); der Prozessname in Klammern kann Leerzeichen enthalten.
                started = float(file.read().rsplit(")", 1)[1].split()[19])
        except (OSError, ValueError, IndexError):
            continue
        moment = boot + started / ticks
        best = moment if best is None else min(best, moment)
    return best


def restart_session_manager(run: Run = run_command) -> bool:
    """Startet WirePlumber neu, damit geänderte Einstellungen gelten. Der Ton setzt kurz aus."""
    code, _output = run(["systemctl", "--user", "restart", "wireplumber.service"])
    return code == 0


# ------------------------------------------------------------------------------ SBC-XQ-Fix

FIX_MARKER = b"UTWS_CONTROL_SBC_XQ_BITPOOL_53"
SBC_PLUGIN = Path("/usr/lib/spa-0.2/bluez5/libspa-codec-bluez5-sbc.so")
FIX_SCRIPT = Path(__file__).resolve().parent / "data" / "sbc-xq-fix.sh"
FIX_BITPOOL = 53


def fix_state_file() -> Path:
    base = os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state")
    return Path(base) / "utws-control" / "sbc-xq-fix.json"


def sbc_bitrate_kbps(bitpool: int, rate: int, channels: int = 2, dual: bool = True) -> int:
    """Bitrate von SBC mit 8 Subbändern und 16 Blöcken (so nutzt es PipeWire) in kbit/s."""
    if dual:
        frame = 4 + (4 * 8 * channels) // 8 + -(-(16 * channels * bitpool) // 8)
    else:
        frame = 4 + (4 * 8 * channels) // 8 + -(-(8 + 16 * bitpool) // 8)
    return round(frame * 8 * rate / (8 * 16) / 1000)


class FixState(enum.Enum):
    ACTIVE = "active"            # Kennung steht in der installierten Bibliothek
    INACTIVE = "inactive"        # noch nie angewendet
    OVERWRITTEN = "overwritten"  # war angewendet, ein Paket-Update hat ihn ersetzt
    UNAVAILABLE = "unavailable"  # kein PipeWire-SBC-Codec installiert, nichts zu prüfen


@dataclass(frozen=True)
class FixStatus:
    state: FixState
    # Paket, dem die Bibliothek gehört, und seine installierte Version (None: nicht ermittelbar, z. B. kein pacman).
    package: str | None = None
    version: str | None = None
    # Version, für die der Fix zuletzt angewendet wurde (aus der Statusdatei des Skripts).
    applied_version: str | None = None
    # Aktiv, aber die laufenden Audiodienste haben noch die alte Bibliothek geladen.
    restart_needed: bool = False


def fix_status(
    plugin: Path = SBC_PLUGIN,
    state_file: Path | None = None,
    run: Run = run_command,
    started: Callable[[str], float | None] = process_start_time,
) -> FixStatus:
    try:
        data = plugin.read_bytes()
        modified = plugin.stat().st_mtime
    except OSError:
        return FixStatus(FixState.UNAVAILABLE)

    package = version = None
    code, output = run(["pacman", "-Qqo", str(plugin)])
    if code == 0 and output.strip():
        package = output.strip().splitlines()[0]
        code, output = run(["pacman", "-Q", package])
        parts = output.split()
        if code == 0 and len(parts) >= 2:
            version = parts[1]

    applied = None
    try:
        record = json.loads((state_file or fix_state_file()).read_text(encoding="utf-8"))
        if isinstance(record, dict) and isinstance(record.get("version"), str):
            applied = record["version"]
    except (OSError, ValueError):
        pass

    if FIX_MARKER in data:
        # Die Codec-Bibliotheken lädt WirePlumber (dort läuft der Bluetooth-Monitor).
        since = started("wireplumber")
        return FixStatus(FixState.ACTIVE, package, version, applied or version, restart_needed=since is not None and modified > since)
    return FixStatus(FixState.OVERWRITTEN if applied else FixState.INACTIVE, package, version, applied)


# Terminal → Argumente vor dem auszuführenden Befehl.
TERMINALS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("xdg-terminal-exec", ()),
    ("kgx", ("-e",)),
    ("ptyxis", ("--",)),
    ("gnome-terminal", ("--",)),
    ("konsole", ("-e",)),
    ("alacritty", ("-e",)),
    ("kitty", ()),
    ("foot", ()),
    ("xterm", ("-e",)),
)


def find_terminal(which: Callable[[str], str | None] = shutil.which) -> list[str] | None:
    """Das erste vorhandene Terminal als Befehlsanfang, an den der eigentliche Befehl angehängt wird."""
    for program, arguments in TERMINALS:
        path = which(program)
        if path:
            return [path, *arguments]
    return None


def fix_command(script: Path = FIX_SCRIPT, language: str | None = None) -> list[str]:
    return ["bash", str(script)] + (["--lang", language] if language else [])


def fix_command_text(script: Path = FIX_SCRIPT) -> str:
    """Der Befehl zum Kopieren, falls kein Terminal gefunden wurde."""
    return "bash '" + str(script).replace("'", "'\\''") + "'"


def open_fix_terminal(
    language: str = "de",
    script: Path = FIX_SCRIPT,
    which: Callable[[str], str | None] = shutil.which,
    spawn: Callable[..., object] = subprocess.Popen,
) -> bool:
    """Öffnet ein Terminal mit dem Fix-Skript. False: kein Terminal gefunden oder Start gescheitert."""
    terminal = find_terminal(which)
    if terminal is None or not script.is_file():
        return False
    try:
        # Die Sprache geht als Argument mit: Ein schon laufendes Terminal übernimmt den Befehl, nicht unsere Umgebung.
        spawn(terminal + fix_command(script, language), start_new_session=True,
              stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except OSError:
        return False


# ------------------------------------------------- Höhere SBC-XQ-Bitrate unter PulseAudio
#
# Unter PulseAudio braucht es keinen Neubau, nur eine Zeile im Startskript und einen Neustart des
# Dienstes. Belegt an den Quellen:
#   * pulseaudio-modules-bt (README „Module Arguments“, a2dp/a2dp_sbc.c, module-bluez5-discover.c):
#     `load-module module-bluetooth-discover a2dp_config="sbc_cmode=dual sbc_max_bp=53"`; der erzwungene
#     Bitpool ersetzt den ausgehandelten, module-bluetooth-discover reicht alle Argumente durch.
#   * PulseAudio 13.0 und 17.0, core-util.c pa_open_config_file(): Startskript ist
#     $PULSE_CONFIG_PATH/default.pa, sonst ~/.pulse/default.pa, sonst ~/.config/pulse/default.pa, sonst
#     /etc/pulse/default.pa. Eine eigene Datei ersetzt also das Systemskript und muss es einbinden.
#   * cli-command.c: `.include`, `.nofail`, `.fail`, `unload-module <name>` (entlädt sofort).
#   * PulseAudio ab 15 (a2dp-codec-sbc.c, a2dp-codec-util.c): feste Codecs sbc_xq_453/512/552, umschaltbar
#     wie jeder Codec; ein Argument für den Bitpool gibt es dort nicht.

PULSE_BEGIN = "### >>> utws-control: SBC mit Bitpool 53 – von UTWS Control verwaltet, bitte nicht von Hand ändern"
PULSE_END = "### <<< utws-control"
PULSE_SYSTEM_SCRIPT = Path("/etc/pulse/default.pa")
PULSE_FORCED = (("sbc_cmode", "dual"), ("sbc_max_bp", str(FIX_BITPOOL)))
PULSE_MODULE_PATTERNS = (
    "/usr/lib/pulseaudio/modules", "/usr/lib/pulse-*/modules", "/usr/lib64/pulseaudio/modules",
    "/usr/lib64/pulse-*/modules", "/usr/lib/*/pulseaudio/modules", "/usr/lib/*/pulse-*/modules",
)
_DISCOVER_MODULES = ("module-bluetooth-discover", "module-bluez5-discover")
_LOAD_DISCOVER = re.compile(r"^\s*load-module\s+module-(?:bluetooth|bluez5)-discover\b(.*)$")
_A2DP_CONFIG = re.compile(r"""\ba2dp_config=(?:"([^"]*)"|'([^']*)'|(\S*))""")


def pulse_user_script(home: Path | None = None, environment: dict | None = None) -> Path:
    """Das Startskript des Benutzers in der Reihenfolge, in der PulseAudio es sucht."""
    environment = os.environ if environment is None else environment
    home = home or Path(os.path.expanduser("~"))
    if environment.get("PULSE_CONFIG_PATH"):
        return Path(environment["PULSE_CONFIG_PATH"]) / "default.pa"
    legacy = home / ".pulse" / "default.pa"
    return legacy if legacy.is_file() else home / ".config" / "pulse" / "default.pa"


def merge_discover_arguments(existing: str) -> str:
    """Argumente für module-bluetooth-discover: die vorhandenen, ergänzt um Dual Channel und Bitpool 53."""
    match = _A2DP_CONFIG.search(existing)
    inner = next((group for group in match.groups() if group is not None), "") if match else ""
    rest = (existing[:match.start()] + existing[match.end():]) if match else existing
    forced = dict(PULSE_FORCED)
    pairs = []
    for token in inner.split():
        key, _separator, value = token.partition("=")
        if key in forced:
            continue
        # Ein fester Mindest-Bitpool über 53 stünde im Widerspruch zum Höchstwert.
        if key == "sbc_min_bp" and value.isdigit() and int(value) > FIX_BITPOOL:
            continue
        pairs.append(token)
    pairs += [f"{key}={value}" for key, value in PULSE_FORCED]
    return " ".join([*rest.split(), 'a2dp_config="' + " ".join(pairs) + '"'])


def _has_forced(arguments: str) -> bool:
    match = _A2DP_CONFIG.search(arguments)
    inner = next((group for group in match.groups() if group is not None), "") if match else ""
    return all(f"{key}={value}" in inner.split() for key, value in PULSE_FORCED)


def _split_block(text: str) -> tuple[list[str], list[str]]:
    """Trennt (fremde Zeilen, Zeilen unseres Blocks ohne die beiden Markierungen)."""
    outside: list[str] = []
    block: list[str] = []
    inside = False
    for line in text.splitlines():
        if line.strip() == PULSE_BEGIN:
            inside = True
        elif inside and line.strip() == PULSE_END:
            inside = False
        elif inside:
            block.append(line)
        else:
            outside.append(line)
    return outside, block


def _discover_arguments(lines: Iterable[str]) -> str | None:
    """Argumente der letzten wirksamen Zeile, die die Bluetooth-Erkennung lädt (None: keine)."""
    found = None
    for line in lines:
        match = _LOAD_DISCOVER.match(line.split("#", 1)[0])
        if match:
            found = match.group(1).strip()
    return found


class PulseScript:
    """Unser Abschnitt im PulseAudio-Startskript des Benutzers (nur eigene Zeilen, rückstandsfrei entfernbar)."""

    def __init__(self, path: Path | None = None, system_script: Path = PULSE_SYSTEM_SCRIPT) -> None:
        self.path = path or pulse_user_script()
        self.system_script = system_script

    def _read(self, path: Path) -> str | None:
        try:
            return path.read_text(encoding="utf-8", errors="surrogateescape")
        except OSError:
            return None

    def configured(self) -> bool:
        text = self._read(self.path)
        lines = [line.strip() for line in (text or "").splitlines()]
        return PULSE_BEGIN in lines and PULSE_END in lines

    def render(self) -> str | None:
        """Der neue Inhalt der Datei mit unserem Abschnitt; None, wenn es kein Systemskript zum Einbinden gibt."""
        text = self._read(self.path)
        outside, _block = _split_block(text or "")
        own_file = not any(line.strip() for line in outside)
        block = [PULSE_BEGIN]
        if own_file:
            # Ohne eigene Datei gilt das Systemskript; mit ihr nur noch sie – also bindet sie es ein.
            system = self._read(self.system_script)
            if system is None:
                return None
            block.append(f".include {self.system_script}")
            existing = _discover_arguments(system.splitlines())
        else:
            existing = _discover_arguments(outside)
            if existing is None:
                existing = _discover_arguments((self._read(self.system_script) or "").splitlines())
        block += [
            ".nofail",
            *[f"unload-module {module}" for module in _DISCOVER_MODULES],
            ".fail",
            f"load-module {_DISCOVER_MODULES[0]} {merge_discover_arguments(existing or '')}",
            PULSE_END,
        ]
        while outside and not outside[-1].strip():
            outside.pop()
        return "\n".join([*outside, *([""] if outside else []), *block]) + "\n"

    def _write(self, text: str) -> bool:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_name(self.path.name + ".utws-control.tmp")
            temporary.write_text(text, encoding="utf-8", errors="surrogateescape")
            os.replace(temporary, self.path)
            return True
        except OSError:
            return False

    def enable(self) -> bool:
        text = self.render()
        return text is not None and self._write(text)

    def disable(self) -> bool:
        """Entfernt unseren Abschnitt; bleibt nichts übrig, verschwindet die Datei."""
        text = self._read(self.path)
        if text is None:
            return True
        outside, block = _split_block(text)
        while outside and not outside[-1].strip():
            outside.pop()
        if not any(line.strip() for line in outside):
            try:
                self.path.unlink(missing_ok=True)
                return True
            except OSError:
                return False
        # Hat jemand unsere Datei um eigene Zeilen ergänzt, muss das Systemskript eingebunden bleiben.
        include = [line for line in block if line.startswith(".include ")]
        return self._write("\n".join([*include, *outside]) + "\n")


class PulseFixState(enum.Enum):
    ACTIVE = "active"            # das laufende PulseAudio sendet SBC mit Bitpool 53
    PENDING = "pending"          # eingetragen, aber PulseAudio läuft noch ohne: Neustart nötig
    INACTIVE = "inactive"        # möglich, aber nicht eingerichtet
    BUILTIN = "builtin"          # PulseAudio ab 15: feste Stufen als Codecs, kein Bitpool per Konfiguration
    UNAVAILABLE = "unavailable"  # dieses PulseAudio kann beides nicht


@dataclass(frozen=True)
class PulseFixStatus:
    state: PulseFixState
    # Unser Abschnitt steht im Startskript.
    configured: bool = False
    # Das laufende PulseAudio hat die Einstellung geladen (None: Modulliste nicht lesbar).
    loaded: bool | None = None
    script: Path | None = None

    @property
    def restart_needed(self) -> bool:
        """Startskript und laufender Dienst passen nicht zusammen."""
        if self.state in (PulseFixState.BUILTIN, PulseFixState.UNAVAILABLE) or self.loaded is None:
            return self.state is PulseFixState.PENDING
        return self.configured != self.loaded


def pulse_module_directories(run: Run = run_command, patterns: Iterable[str] = PULSE_MODULE_PATTERNS) -> list[Path]:
    """Ordner, in denen PulseAudio seine Module sucht."""
    directories: list[Path] = []
    code, output = run(["pulseaudio", "--dump-conf"])
    if code == 0:
        for line in output.splitlines():
            key, _separator, value = line.partition("=")
            if key.strip() == "dl-search-path":
                directories += [Path(part) for part in value.strip().split(":") if part]
    for pattern in patterns:
        directories += [Path(found) for found in sorted(glob.glob(pattern))]
    unique: list[Path] = []
    for directory in directories:
        if directory not in unique and directory.is_dir():
            unique.append(directory)
    return unique


def pulse_capabilities(directories: Iterable[Path]) -> tuple[bool, bool]:
    """(kennt `a2dp_config` wie pulseaudio-modules-bt, bringt eigene SBC-XQ-Codecs mit)."""
    configurable = builtin = False
    for directory in directories:
        for name in ("module-bluez5-discover.so", "libbluez5-util.so"):
            try:
                data = (directory / name).read_bytes()
            except OSError:
                continue
            configurable = configurable or b"a2dp_config" in data
            builtin = builtin or b"sbc_xq_552" in data
    return configurable, builtin


def parse_pulse_modules(output: str) -> list[tuple[str, str]]:
    """`pactl list modules short` → (Modulname, Argumente)."""
    modules = []
    for line in output.splitlines():
        parts = line.split("\t")
        if len(parts) >= 2:
            modules.append((parts[1].strip(), parts[2].strip() if len(parts) > 2 else ""))
    return modules


def pulse_fix_status(
    script: PulseScript | None = None,
    run: Run = run_command,
    directories: Iterable[Path] | None = None,
) -> PulseFixStatus:
    script = script or PulseScript()
    configurable, builtin = pulse_capabilities(pulse_module_directories(run) if directories is None else directories)
    if not configurable:
        return PulseFixStatus(PulseFixState.BUILTIN if builtin else PulseFixState.UNAVAILABLE, script=script.path)
    configured = script.configured()
    loaded: bool | None = None
    code, output = run(["pactl", "list", "modules", "short"])
    if code == 0:
        loaded = any(name in _DISCOVER_MODULES and _has_forced(arguments) for name, arguments in parse_pulse_modules(output))
    if loaded:
        state = PulseFixState.ACTIVE
    else:
        state = PulseFixState.PENDING if configured else PulseFixState.INACTIVE
    return PulseFixStatus(state, configured, loaded, script.path)


def restart_pulseaudio(run: Run = run_command) -> bool:
    """Startet PulseAudio neu, damit das Startskript neu gelesen wird. Laufende Wiedergabe bricht ab."""
    code, _output = run(["systemctl", "--user", "is-active", "--quiet", "pulseaudio.service"])
    if code == 0:
        code, _output = run(["systemctl", "--user", "restart", "pulseaudio.service"])
        return code == 0
    # Ohne systemd-Dienst: beenden und wieder starten (wie es `pulseaudio --help` beschreibt).
    run(["pulseaudio", "--kill"])
    code, _output = run(["pulseaudio", "--start"])
    return code == 0
