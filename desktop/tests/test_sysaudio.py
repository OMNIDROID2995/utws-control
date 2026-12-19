"""Systemaudio: Erkennung, Codec der Bluetooth-Karte, WirePlumber-Drop-in und SBC-XQ-Fix.

Die Beispielausgaben stammen von einem echten System (Arch, PipeWire 1.6.12, WirePlumber 0.5.19,
UTWS5 verbunden); nur die Karten ohne Belang sind gekürzt.
"""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from utws5 import sysaudio
from utws5.sysaudio import AudioStack, BluetoothSettings, Codec, FixState, SettingsFile

ADDRESS = "00:11:22:33:44:55"
CARD = "bluez_card.00_11_22_33_44_55"

PACTL_INFO_PIPEWIRE = """Server String: /run/user/1000/pulse/native
Library Protocol Version: 35
Server Protocol Version: 35
Is Local: yes
Client Index: 337
Tile Size: 65472
User Name: user
Host Name: host
Server Name: PulseAudio (on PipeWire 1.6.12)
Server Version: 15.0.0
Default Sample Specification: float32le 2ch 48000Hz
Default Channel Map: front-left,front-right
Default Sink: alsa_output.pci-0000_06_00.1.hdmi-stereo
Default Source: bluez_input.00:11:22:33:44:55
Cookie: 5121:8f52
"""

PACTL_INFO_PULSEAUDIO = """Server String: /run/user/1000/pulse/native
Server Name: pulseaudio
Server Version: 17.0
Default Sink: bluez_sink.00_11_22_33_44_55.a2dp_sink
"""

CARDS_JSON = r'''[{"index":53,"name":"alsa_card.pci-0000_06_00.1","driver":"alsa","properties":{"device.api":"alsa"},"profiles":{"off":{"description":"Aus","sinks":0,"sources":0,"priority":0,"available":true}},"active_profile":"output:hdmi-stereo"},{"index":321,"name":"bluez_card.00_11_22_33_44_55","driver":"module-bluez5-device.c","owner_module":null,"properties":{"device.api":"bluez5","device.bus":"bluetooth","media.class":"Audio/Device","device.name":"bluez_card.00_11_22_33_44_55","device.description":"FIIO UTWS5","device.alias":"FIIO UTWS5","device.form_factor":"headset","device.icon_name":"audio-headset-bluetooth","device.string":"00:11:22:33:44:55","api.bluez5.icon":"audio-headset","api.bluez5.path":"/org/bluez/hci0/dev_00_11_22_33_44_55","api.bluez5.address":"00:11:22:33:44:55","api.bluez5.device":"26","api.bluez5.class":"0x240404","api.bluez5.connection":"connected","bluez5.profile":"off","spa.object.id":"11","bluez5.a2dp.ldac.quality":"mq","factory.id":"15","client.id":"51","object.id":"95","object.serial":"321"},"profiles":{"off":{"description":"Aus","sinks":0,"sources":0,"priority":0,"available":true},"a2dp-sink-sbc":{"description":"High Fidelity-Wiedergabe (A2DP-Senke, Codec SBC)","sinks":1,"sources":0,"priority":132,"available":true},"a2dp-sink-sbc_xq":{"description":"High Fidelity-Wiedergabe (A2DP-Senke, Codec SBC-XQ)","sinks":1,"sources":0,"priority":131,"available":true},"a2dp-sink":{"description":"High Fidelity-Wiedergabe (A2DP-Senke, Codec LDAC)","sinks":1,"sources":0,"priority":133,"available":true},"headset-head-unit-cvsd":{"description":"Sprechkopfhörer-Einheit (HSP/HFP, Codec CVSD)","sinks":1,"sources":1,"priority":5,"available":true},"headset-head-unit":{"description":"Sprechkopfhörer-Einheit (HSP/HFP, Codec MSBC)","sinks":1,"sources":1,"priority":6,"available":true}},"active_profile":"a2dp-sink-sbc_xq"}]'''

SINKS_JSON = r'''[{"index":162,"state":"SUSPENDED","name":"alsa_output.pci-0000_06_00.1.hdmi-stereo","sample_specification":"s32le 2ch 48000Hz","properties":{"device.name":"alsa_card.pci-0000_06_00.1"}},{"index":328,"state":"SUSPENDED","name":"bluez_output.00_11_22_33_44_55.1","sample_specification":"s16le 2ch 48000Hz","properties":{"api.bluez5.profile":"a2dp-sink","api.bluez5.codec":"sbc_xq","api.bluez5.address":"00:11:22:33:44:55","device.name":"bluez_card.00_11_22_33_44_55"}}]'''

LIST_CODECS = '[{"name":"8","description":"LDAC"},{"name":"1","description":"SBC"},{"name":"2","description":"SBC-XQ"}]\n'

CARDS_TEXT = """Card #53
	Name: alsa_card.pci-0000_06_00.1
	Driver: alsa
	Properties:
		device.api = "alsa"
	Profiles:
		off: Off (sinks: 0, sources: 0, priority: 0, available: yes)
	Active Profile: output:hdmi-stereo

Card #321
	Name: bluez_card.00_11_22_33_44_55
	Driver: module-bluez5-device.c
	Owner Module: n/a
	Properties:
		device.api = "bluez5"
		device.description = "FIIO UTWS5"
		device.icon_name = "audio-headset-bluetooth"
		api.bluez5.address = "00:11:22:33:44:55"
		bluez5.a2dp.ldac.quality = "mq"
	Profiles:
		off: Off (sinks: 0, sources: 0, priority: 0, available: yes)
		a2dp-sink-sbc: High Fidelity Playback (A2DP Sink, codec SBC) (sinks: 1, sources: 0, priority: 132, available: yes)
		a2dp-sink-sbc_xq: High Fidelity Playback (A2DP Sink, codec SBC-XQ) (sinks: 1, sources: 0, priority: 131, available: yes)
		a2dp-sink: High Fidelity Playback (A2DP Sink, codec LDAC) (sinks: 1, sources: 0, priority: 133, available: yes)
	Active Profile: a2dp-sink-sbc_xq
	Ports:
		headset-output: Headphones (type: Headset, priority: 0, latency offset: 0 usec, available)
			Properties:
				port.type = "headset"
				device.icon_name = "audio-headphones-bluetooth"
			Part of profile(s): a2dp-sink-sbc, a2dp-sink-sbc_xq, a2dp-sink
"""


class Programs:
    """Ersetzt den Programmstarter: Befehl (als Text) → (Exit-Code, Ausgabe)."""

    def __init__(self, answers: dict[str, tuple[int, str]]) -> None:
        self.answers = answers
        self.calls: list[list[str]] = []

    def __call__(self, command: list[str]) -> tuple[int, str]:
        self.calls.append(command)
        return self.answers.get(" ".join(command), (127, ""))


# ------------------------------------------------------------------------------ Erkennung

def test_detects_pipewire_with_wireplumber():
    run = Programs({
        "pactl info": (0, PACTL_INFO_PIPEWIRE),
        "wireplumber --version": (0, "wireplumber\nCompiled with libwireplumber 0.5.19\nLinked with libwireplumber 0.5.19\n"),
    })
    stack = sysaudio.detect_stack(run, lambda: {"pipewire", "pipewire-pulse", "wireplumber"})
    assert stack == AudioStack("pipewire", "1.6.12", True, "wireplumber", "0.5.19")
    assert stack.can_switch_codec and stack.settings_problem is None


def test_detects_plain_pulseaudio():
    stack = sysaudio.detect_stack(Programs({"pactl info": (0, PACTL_INFO_PULSEAUDIO)}), lambda: {"pulseaudio"})
    assert stack == AudioStack("pulseaudio", "17.0", True, None, None)
    assert stack.can_switch_codec and stack.settings_problem == "pulseaudio"


def test_detects_pipewire_without_pulse_interface_and_media_session():
    run = Programs({"pipewire --version": (0, "pipewire\nCompiled with libpipewire 0.3.40\nLinked with libpipewire 0.3.40\n")})
    stack = sysaudio.detect_stack(run, lambda: {"pipewire", "pipewire-media-"})
    assert stack == AudioStack("pipewire", "0.3.40", False, "pipewire-media-session", None)
    assert not stack.can_switch_codec and stack.settings_problem == "media-session"


def test_detects_nothing_and_old_wireplumber():
    assert sysaudio.detect_stack(Programs({}), lambda: set()) == AudioStack()
    assert AudioStack().settings_problem == "no-audio"
    assert AudioStack("pipewire", "0.3.80", True, "wireplumber", "0.4.17").settings_problem == "old-wireplumber"
    assert AudioStack("pipewire", "1.0", True, None, None).settings_problem == "no-session-manager"


# -------------------------------------------------------------------------- Karte und Codec

def card_programs(**overrides) -> Programs:
    answers = {
        "pactl -f json list cards": (0, CARDS_JSON),
        f"pactl send-message /card/{CARD}/bluez list-codecs": (0, LIST_CODECS),
        f"pactl send-message /card/{CARD}/bluez get-codec": (0, '"2"\n'),
        "pactl -f json list sinks": (0, SINKS_JSON),
    }
    answers.update(overrides)
    return Programs(answers)


def test_reads_card_from_real_output():
    card = sysaudio.read_card(ADDRESS.lower(), card_programs())
    assert card.name == CARD
    assert card.active_profile == "a2dp-sink-sbc_xq" and card.is_a2dp
    assert card.profile_description == "High Fidelity-Wiedergabe (A2DP-Senke, Codec SBC-XQ)"
    assert card.codecs == (Codec("8", "LDAC"), Codec("1", "SBC"), Codec("2", "SBC-XQ"))
    assert card.active_codec == "2" and card.active_codec_description == "SBC-XQ"
    assert card.sample_spec == "s16le 2ch 48000Hz"
    assert sysaudio.describe_sample_spec(card.sample_spec) == (48000, 16, 2)
    # Der wirksame Wert der dauerhaften Einstellung steht in den Eigenschaften der Karte.
    assert card.properties[sysaudio.KEY_LDAC] == "mq"


def test_card_missing_when_device_is_not_an_audio_device_here():
    assert sysaudio.read_card("AA:BB:CC:DD:EE:FF", card_programs()) is None
    assert sysaudio.read_card(ADDRESS, Programs({})) is None


def test_falls_back_to_text_output_of_old_pactl():
    run = card_programs(**{"pactl -f json list cards": (1, ""), "pactl list cards": (0, CARDS_TEXT), "pactl -f json list sinks": (1, "")})
    card = sysaudio.read_card(ADDRESS, run)
    assert card.active_profile == "a2dp-sink-sbc_xq"
    assert card.profile_description == "High Fidelity Playback (A2DP Sink, codec SBC-XQ)"
    assert card.properties["device.icon_name"] == "audio-headset-bluetooth"  # nicht die des Anschlusses
    assert card.properties[sysaudio.KEY_LDAC] == "mq"
    assert card.active_codec == "2" and card.sample_spec is None


def test_codec_answers_of_pulseaudio_and_garbage():
    assert sysaudio.parse_codecs('[{"name":"sbc","description":"SBC"},{"name":"ldac_hq","description":"LDAC (High Quality)"}]') == (
        Codec("sbc", "SBC"), Codec("ldac_hq", "LDAC (High Quality)"))
    assert sysaudio.parse_active_codec('"sbc"') == "sbc"
    assert sysaudio.parse_active_codec("null") is None
    assert sysaudio.parse_codecs("") == () and sysaudio.parse_codecs("{}") == ()
    assert sysaudio.parse_active_codec("") is None
    assert sysaudio.describe_sample_spec("float32le 2ch 48000Hz") == (48000, None, 2)
    assert sysaudio.describe_sample_spec("s24le 2ch 96000Hz") == (96000, 24, 2)
    assert sysaudio.describe_sample_spec(None) is None


def test_switch_codec_sends_the_name_as_json_text():
    run = Programs({f'pactl send-message /card/{CARD}/bluez switch-codec "8"': (0, "")})
    assert sysaudio.switch_codec(ADDRESS, "8", run)
    assert run.calls == [["pactl", "send-message", f"/card/{CARD}/bluez", "switch-codec", '"8"']]
    assert not sysaudio.switch_codec(ADDRESS, "9", run)


# ----------------------------------------------------------------- Dauerhafte Einstellungen

def test_dropin_roundtrip_and_removal(tmp_path):
    file = SettingsFile(tmp_path / "wireplumber" / "wireplumber.conf.d")
    assert not file.exists() and file.read() == (BluetoothSettings(), None)

    wanted = BluetoothSettings(ldac_quality="hq", aac_bitratemode=3, sbc_xq=True, default_rate=96000)
    assert file.write(wanted, ADDRESS.lower())
    assert file.path.name == "90-utws-control-bluetooth.conf"
    assert file.read() == (wanted, ADDRESS)
    text = file.path.read_text(encoding="utf-8")
    assert 'bluez5.a2dp.ldac.quality = "hq"' in text and "bluez5.a2dp.aac.bitratemode = 3" in text
    assert "bluez5.enable-sbc-xq = true" in text and "bluez5.default.rate = 96000" in text
    assert f'device.name = "{CARD}"' in text

    # Nur ein Schlüssel gesetzt: die anderen Abschnitte fehlen ganz.
    assert file.write(BluetoothSettings(sbc_xq=False), ADDRESS)
    text = file.path.read_text(encoding="utf-8")
    assert "bluez5.enable-sbc-xq = false" in text and "monitor.bluez.rules" not in text and "ldac" not in text.split("\n", 3)[3]

    # Alles auf Voreinstellung: die Datei verschwindet, der Ordner bleibt.
    assert file.write(BluetoothSettings(), ADDRESS)
    assert not file.exists() and file.directory.is_dir()
    assert file.remove()  # noch einmal entfernen ist kein Fehler


def test_dropin_rejects_values_outside_the_documented_ones(tmp_path):
    file = SettingsFile(tmp_path)
    assert file.write(BluetoothSettings(ldac_quality='hq" } evil = "x', aac_bitratemode=9, sbc_xq="yes", default_rate=12345), ADDRESS)
    assert not file.exists()  # nichts Gültiges übrig → keine Datei
    assert file.write(BluetoothSettings(ldac_quality="sq"), 'x" } ]')
    text = file.path.read_text(encoding="utf-8")
    assert "monitor.bluez.rules" not in text and 'x"' not in text  # ohne gültige Adresse keine Geräteregel
    assert file.read() == (BluetoothSettings(ldac_quality="sq"), None)


def test_dropin_without_device_only_writes_global_keys(tmp_path):
    text = sysaudio.render_dropin(BluetoothSettings(ldac_quality="hq", sbc_xq=True), None)
    assert "bluez5.enable-sbc-xq = true" in text and "monitor.bluez.rules" not in text


@pytest.mark.skipif(shutil.which("spa-json-dump") is None, reason="spa-json-dump (PipeWire) fehlt")
def test_dropin_is_valid_spa_json(tmp_path):
    file = SettingsFile(tmp_path)
    file.write(BluetoothSettings("mq", 0, False, 44100), ADDRESS)
    result = subprocess.run(["spa-json-dump", str(file.path)], capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr
    data = json.loads(result.stdout)
    assert data["monitor.bluez.properties"] == {"bluez5.enable-sbc-xq": False, "bluez5.default.rate": 44100}
    rule = data["monitor.bluez.rules"][0]
    assert rule["matches"] == [{"device.name": CARD}]
    assert rule["actions"]["update-props"] == {"bluez5.a2dp.ldac.quality": "mq", "bluez5.a2dp.aac.bitratemode": 0}


def test_finds_other_files_that_set_the_same_keys(tmp_path):
    file = SettingsFile(tmp_path / "user")
    file.write(BluetoothSettings(ldac_quality="hq"), ADDRESS)
    (tmp_path / "user" / "51-bluez-ldac-hq.conf").write_text(
        'monitor.bluez.rules = [ { matches = [ { device.name = "~bluez_card.*" } ]\n'
        '  actions = { update-props = { bluez5.a2dp.ldac.quality = "mq" } } } ]\n', encoding="utf-8")
    (tmp_path / "user" / "10-comment.conf").write_text("# bluez5.enable-sbc-xq = true\n", encoding="utf-8")
    system = tmp_path / "system"
    system.mkdir()
    (system / "20-rate.conf").write_text("monitor.bluez.properties = { bluez5.default.rate = 48000 }\n", encoding="utf-8")
    keys = [sysaudio.KEY_LDAC, sysaudio.KEY_AAC, sysaudio.KEY_SBC_XQ, sysaudio.KEY_RATE]
    assert file.other_files_setting(keys, [system, tmp_path / "missing"]) == {
        sysaudio.KEY_LDAC: ["51-bluez-ldac-hq.conf"], sysaudio.KEY_RATE: ["20-rate.conf"]}


def test_pending_restart_is_derived_from_file_times(tmp_path):
    file = SettingsFile(tmp_path)
    file.write(BluetoothSettings(sbc_xq=True), None)
    written = file.path.stat().st_mtime
    assert file.changed_since(written - 10)      # Dienst lief schon vorher → Neustart steht aus
    assert not file.changed_since(written + 10)  # Dienst danach gestartet → gilt bereits
    assert not file.changed_since(None)          # Dienst läuft nicht


def test_restart_uses_the_user_service():
    run = Programs({"systemctl --user restart wireplumber.service": (0, "")})
    assert sysaudio.restart_session_manager(run)
    assert not sysaudio.restart_session_manager(Programs({}))


# ------------------------------------------------------------------------------ SBC-XQ-Fix

PACMAN = {
    "pacman -Q pipewire-audio": (0, "pipewire-audio 1:1.6.12-1\n"),
}


def pacman_for(plugin: Path) -> Programs:
    return Programs({f"pacman -Qqo {plugin}": (0, "pipewire-audio\n"), **PACMAN})


def test_fix_status_distinguishes_all_states(tmp_path):
    plugin = tmp_path / "libspa-codec-bluez5-sbc.so"
    state = tmp_path / "sbc-xq-fix.json"
    no_service = lambda name: None

    assert sysaudio.fix_status(plugin, state, Programs({}), no_service).state is FixState.UNAVAILABLE

    plugin.write_bytes(b"\x7fELF" + b"\0" * 64 + b"SBC-XQ\0")
    status = sysaudio.fix_status(plugin, state, pacman_for(plugin), no_service)
    assert status.state is FixState.INACTIVE and (status.package, status.version) == ("pipewire-audio", "1:1.6.12-1")

    # Früher angewendet, inzwischen hat ein Update die Bibliothek ersetzt.
    state.write_text('{"package": "pipewire-audio", "version": "1:1.6.11-1", "sha256": "x", "applied": "2026-12-01T10:00:00+01:00"}\n')
    status = sysaudio.fix_status(plugin, state, pacman_for(plugin), no_service)
    assert status.state is FixState.OVERWRITTEN and status.applied_version == "1:1.6.11-1" and status.version == "1:1.6.12-1"

    plugin.write_bytes(b"\x7fELF" + b"\0" * 64 + sysaudio.FIX_MARKER + b"\0")
    status = sysaudio.fix_status(plugin, state, pacman_for(plugin), no_service)
    assert status.state is FixState.ACTIVE and not status.restart_needed

    # Läuft WirePlumber schon länger, als die Bibliothek alt ist, hat es noch die alte geladen.
    modified = plugin.stat().st_mtime
    assert sysaudio.fix_status(plugin, state, pacman_for(plugin), lambda name: modified - 60).restart_needed
    assert not sysaudio.fix_status(plugin, state, pacman_for(plugin), lambda name: modified + 60).restart_needed

    # Ohne pacman bleibt die Erkennung über die Kennung erhalten.
    status = sysaudio.fix_status(plugin, tmp_path / "missing.json", Programs({}), no_service)
    assert status.state is FixState.ACTIVE and status.package is None


def test_bitrates_of_the_fix():
    # Dual Channel, 8 Subbänder, 16 Blöcke – so überträgt SBC-XQ.
    assert sysaudio.sbc_bitrate_kbps(43, 44100) == 507 and sysaudio.sbc_bitrate_kbps(39, 48000) == 504
    assert sysaudio.sbc_bitrate_kbps(53, 44100) == 617 and sysaudio.sbc_bitrate_kbps(53, 48000) == 672
    # Gegenprobe mit dem bekannten Wert für normales SBC (Joint Stereo, Bitpool 53): 328 kbit/s.
    assert sysaudio.sbc_bitrate_kbps(53, 44100, dual=False) == 328


def test_terminal_selection_prefers_the_listed_order():
    available = {"kgx": "/usr/bin/kgx", "xterm": "/usr/bin/xterm"}
    assert sysaudio.find_terminal(available.get) == ["/usr/bin/kgx", "-e"]
    assert sysaudio.find_terminal({"xdg-terminal-exec": "/usr/bin/xdg-terminal-exec", **available}.get) == ["/usr/bin/xdg-terminal-exec"]
    assert sysaudio.find_terminal({"ptyxis": "/usr/bin/ptyxis"}.get) == ["/usr/bin/ptyxis", "--"]
    assert sysaudio.find_terminal({}.get) is None


def test_open_terminal_runs_the_script_with_the_language(tmp_path):
    started = []
    script = tmp_path / "fix.sh"
    script.write_text("#!/bin/sh\n")
    spawn = lambda command, **options: started.append((command, options))
    assert sysaudio.open_fix_terminal("fr", script, {"kgx": "/usr/bin/kgx"}.get, spawn)
    assert started[0][0] == ["/usr/bin/kgx", "-e", "bash", str(script), "--lang", "fr"]
    assert started[0][1]["start_new_session"] is True
    assert not sysaudio.open_fix_terminal("de", script, {}.get, spawn)                      # kein Terminal
    assert not sysaudio.open_fix_terminal("de", tmp_path / "missing.sh", {"kgx": "/usr/bin/kgx"}.get, spawn)
    assert sysaudio.fix_command_text(Path("/opt/it's here/fix.sh")) == "bash '/opt/it'\\''s here/fix.sh'"


# --------------------------------------------------------------------------- Das Skript

SOURCE_EXCERPT = """#include <sbc/sbc.h>

#include "rtp.h"

static uint8_t default_bitpool(uint8_t freq, uint8_t mode, bool xq)
{
	switch (freq) {
	case SBC_SAMPLING_FREQ_44100:
		switch (mode) {
		case SBC_CHANNEL_MODE_MONO:
		case SBC_CHANNEL_MODE_DUAL_CHANNEL:
			return xq ? 43 : 32;

		case SBC_CHANNEL_MODE_STEREO:
		case SBC_CHANNEL_MODE_JOINT_STEREO:
			return xq ? 86 : 64;
		}
		return xq ? 86 : 64;
	case SBC_SAMPLING_FREQ_48000:
		switch (mode) {
		case SBC_CHANNEL_MODE_MONO:
		case SBC_CHANNEL_MODE_DUAL_CHANNEL:
			return xq ? 39 : 29;

		case SBC_CHANNEL_MODE_STEREO:
		case SBC_CHANNEL_MODE_JOINT_STEREO:
			return xq ? 78 : 58;
		}
		return xq ? 78 : 58;
	}
	return xq ? 86 : 64;
}
"""


def run_script(*arguments: str) -> subprocess.CompletedProcess:
    return subprocess.run(["bash", str(sysaudio.FIX_SCRIPT), *arguments, "--lang", "de"], capture_output=True, text=True, timeout=30)


def test_script_exists_and_is_valid_bash():
    assert sysaudio.FIX_SCRIPT.is_file()
    assert subprocess.run(["bash", "-n", str(sysaudio.FIX_SCRIPT)], capture_output=True).returncode == 0
    text = sysaudio.FIX_SCRIPT.read_text(encoding="utf-8")
    assert sysaudio.FIX_MARKER.decode() in text and "set -euo pipefail" in text
    assert "rm " not in text.replace("--rmdeps", "")  # das Skript löscht nichts von sich aus


def test_script_changes_exactly_the_two_xq_bitpools(tmp_path):
    source = tmp_path / "a2dp-codec-sbc.c"
    source.write_text(SOURCE_EXCERPT)
    result = run_script("--patch-only", str(source))
    assert result.returncode == 0, result.stdout + result.stderr
    after = source.read_text()
    before_lines, after_lines = SOURCE_EXCERPT.splitlines(), after.splitlines()
    changed = [line for line in after_lines if line not in before_lines]
    assert [line.strip() for line in changed] == [
        "/* UTWS Control: SBC-XQ (dual channel) uses bitpool 53 instead of 43/39. */",
        '__attribute__((used)) static const char fiio_control_sbc_xq_fix[] = "UTWS_CONTROL_SBC_XQ_BITPOOL_53";',
        "return xq ? 53 : 32;",
        "return xq ? 53 : 29;",
    ]
    assert "return xq ? 86 : 64;" in after and "return xq ? 78 : 58;" in after  # Stereo-Werte unberührt
    # Ein zweiter Lauf ändert nichts mehr.
    assert run_script("--patch-only", str(source)).returncode == 0
    assert source.read_text() == after


def test_script_refuses_a_source_that_looks_different(tmp_path):
    source = tmp_path / "a2dp-codec-sbc.c"
    different = SOURCE_EXCERPT.replace("return xq ? 39 : 29;", "return xq ? 40 : 29;")
    source.write_text(different)
    result = run_script("--patch-only", str(source))
    assert result.returncode == 1
    assert source.read_text() == different
    assert run_script("--patch-only", str(tmp_path / "missing.c")).returncode == 1


# ------------------------------------------------- Höhere SBC-XQ-Bitrate unter PulseAudio
# Auf dem Entwicklungsrechner läuft kein PulseAudio: alles über injizierte Pfade und Ausgaben.

SYSTEM_DEFAULT_PA = """#!/usr/bin/pulseaudio -nF
.fail
load-module module-device-restore
.ifexists module-bluetooth-policy.so
load-module module-bluetooth-policy
.endif
.ifexists module-bluetooth-discover.so
load-module module-bluetooth-discover
.endif
.nofail
.include /etc/pulse/default.pa.d
"""

MODULES_PLAIN = "0\tmodule-device-restore\t\t\n7\tmodule-bluetooth-discover\t\t\n8\tmodule-bluez5-discover\t\t\n"
MODULES_FORCED = ('0\tmodule-device-restore\t\t\n7\tmodule-bluetooth-discover\ta2dp_config="sbc_cmode=dual sbc_max_bp=53"\t\n'
                  '8\tmodule-bluez5-discover\ta2dp_config="sbc_cmode=dual sbc_max_bp=53"\t\n')
LOAD_LINE = 'load-module module-bluetooth-discover a2dp_config="sbc_cmode=dual sbc_max_bp=53"'


def pulse_script(tmp_path: Path) -> sysaudio.PulseScript:
    system = tmp_path / "etc" / "default.pa"
    system.parent.mkdir()
    system.write_text(SYSTEM_DEFAULT_PA, encoding="utf-8")
    return sysaudio.PulseScript(tmp_path / "home" / ".config" / "pulse" / "default.pa", system)


def module_directory(tmp_path: Path, discover: bytes = b"", util: bytes = b"") -> Path:
    directory = tmp_path / "modules"
    directory.mkdir()
    (directory / "module-bluez5-discover.so").write_bytes(b"\x7fELF headset=ofono|native|auto " + discover)
    (directory / "libbluez5-util.so").write_bytes(b"\x7fELF sbc " + util)
    return directory


def test_pulse_start_script_is_searched_like_pulseaudio_does(tmp_path):
    assert sysaudio.pulse_user_script(tmp_path, {}) == tmp_path / ".config" / "pulse" / "default.pa"
    (tmp_path / ".pulse").mkdir()
    (tmp_path / ".pulse" / "default.pa").write_text("", encoding="utf-8")
    assert sysaudio.pulse_user_script(tmp_path, {}) == tmp_path / ".pulse" / "default.pa"
    assert sysaudio.pulse_user_script(tmp_path, {"PULSE_CONFIG_PATH": "/x/y"}) == Path("/x/y/default.pa")


def test_pulse_arguments_keep_what_was_there():
    assert sysaudio.merge_discover_arguments("") == 'a2dp_config="sbc_cmode=dual sbc_max_bp=53"'
    merged = sysaudio.merge_discover_arguments('headset=auto a2dp_config="ldac_eqmid=hq sbc_cmode=stereo sbc_min_bp=60 sbc_max_bp=70"')
    assert merged == 'headset=auto a2dp_config="ldac_eqmid=hq sbc_cmode=dual sbc_max_bp=53"'
    assert sysaudio.merge_discover_arguments("a2dp_config=sbc_min_bp=40") == 'a2dp_config="sbc_min_bp=40 sbc_cmode=dual sbc_max_bp=53"'


def test_pulse_script_creates_an_own_file_that_includes_the_system_script(tmp_path):
    script = pulse_script(tmp_path)
    assert not script.configured()
    assert script.enable()
    lines = script.path.read_text(encoding="utf-8").splitlines()
    assert lines == [
        sysaudio.PULSE_BEGIN,
        f".include {script.system_script}",
        ".nofail",
        "unload-module module-bluetooth-discover",
        "unload-module module-bluez5-discover",
        ".fail",
        LOAD_LINE,
        sysaudio.PULSE_END,
    ]
    assert script.configured()
    before = script.path.read_text(encoding="utf-8")
    assert script.enable() and script.path.read_text(encoding="utf-8") == before  # zweimal ändert nichts
    assert script.disable()
    assert not script.path.exists() and not script.configured()
    assert script.disable()  # nichts mehr da ist kein Fehler


def test_pulse_script_only_touches_its_own_lines_in_an_existing_file(tmp_path):
    script = pulse_script(tmp_path)
    original = ".include /etc/pulse/default.pa\nload-module module-bluetooth-discover headset=auto a2dp_config=\"ldac_eqmid=hq\"\nset-default-sink x\n"
    script.path.parent.mkdir(parents=True)
    script.path.write_text(original, encoding="utf-8")
    assert script.enable() and script.enable()
    text = script.path.read_text(encoding="utf-8")
    assert text.startswith(original)
    block = text[len(original):].splitlines()
    assert block[0] == "" and block[1] == sysaudio.PULSE_BEGIN and block[-1] == sysaudio.PULSE_END
    assert not any(line.startswith(".include") for line in block)
    assert 'load-module module-bluetooth-discover headset=auto a2dp_config="ldac_eqmid=hq sbc_cmode=dual sbc_max_bp=53"' in block
    assert text.count(sysaudio.PULSE_BEGIN) == 1
    assert script.disable()
    assert script.path.read_text(encoding="utf-8") == original


def test_pulse_script_keeps_the_include_when_lines_were_added_to_its_file(tmp_path):
    script = pulse_script(tmp_path)
    assert script.enable()
    with script.path.open("a", encoding="utf-8") as file:
        file.write("set-default-sink x\n")
    assert script.disable()
    assert script.path.read_text(encoding="utf-8") == f".include {script.system_script}\nset-default-sink x\n"


def test_pulse_script_needs_a_system_script_to_include(tmp_path):
    script = sysaudio.PulseScript(tmp_path / "pulse" / "default.pa", tmp_path / "missing.pa")
    assert not script.enable()
    assert not script.path.exists() and not script.path.parent.exists()


def test_pulse_capabilities_are_read_from_the_installed_modules(tmp_path):
    assert sysaudio.pulse_capabilities([tmp_path / "nothing"]) == (False, False)
    directory = module_directory(tmp_path, discover=b"autodetect_mtu a2dp_config")
    assert sysaudio.pulse_capabilities([directory]) == (True, False)
    (directory / "libbluez5-util.so").write_bytes(b"sbc_xq_453 sbc_xq_512 sbc_xq_552")
    (directory / "module-bluez5-discover.so").write_bytes(b"enable_msbc")
    assert sysaudio.pulse_capabilities([directory]) == (False, True)


def test_pulse_module_directories_come_from_the_daemon_and_known_places(tmp_path):
    first, second = tmp_path / "pulse-13.0" / "modules", tmp_path / "other"
    first.mkdir(parents=True)
    second.mkdir()
    run = Programs({"pulseaudio --dump-conf": (0, f"### Read from configuration file\ndl-search-path = {second}:/does/not/exist\n")})
    assert sysaudio.pulse_module_directories(run, [str(tmp_path / "pulse-*" / "modules")]) == [second, first]
    assert sysaudio.pulse_module_directories(Programs({}), [str(tmp_path / "pulse-*" / "modules")]) == [first]


def test_pulse_fix_status_distinguishes_all_states(tmp_path):
    script = pulse_script(tmp_path)
    capable = module_directory(tmp_path, discover=b"a2dp_config")
    plain = Programs({"pactl list modules short": (0, MODULES_PLAIN)})
    forced = Programs({"pactl list modules short": (0, MODULES_FORCED)})

    status = sysaudio.pulse_fix_status(script, plain, [capable])
    assert status.state is sysaudio.PulseFixState.INACTIVE and not status.restart_needed and status.script == script.path

    assert script.enable()
    status = sysaudio.pulse_fix_status(script, plain, [capable])
    assert status.state is sysaudio.PulseFixState.PENDING and status.configured and status.restart_needed

    status = sysaudio.pulse_fix_status(script, forced, [capable])
    assert status.state is sysaudio.PulseFixState.ACTIVE and not status.restart_needed

    # PulseAudio antwortet nicht: eingetragen heißt dann „Neustart nötig“.
    status = sysaudio.pulse_fix_status(script, Programs({}), [capable])
    assert status.state is sysaudio.PulseFixState.PENDING and status.loaded is None and status.restart_needed

    assert script.disable()
    status = sysaudio.pulse_fix_status(script, forced, [capable])
    assert status.state is sysaudio.PulseFixState.ACTIVE and not status.configured and status.restart_needed

    (capable / "module-bluez5-discover.so").write_bytes(b"enable_msbc")
    assert sysaudio.pulse_fix_status(script, plain, [capable]).state is sysaudio.PulseFixState.UNAVAILABLE
    (capable / "libbluez5-util.so").write_bytes(b"sbc_xq_552")
    status = sysaudio.pulse_fix_status(script, plain, [capable])
    assert status.state is sysaudio.PulseFixState.BUILTIN and not status.restart_needed


def test_pulseaudio_restart_uses_the_service_or_the_daemon_itself():
    service = Programs({"systemctl --user is-active --quiet pulseaudio.service": (0, ""),
                        "systemctl --user restart pulseaudio.service": (0, "")})
    assert sysaudio.restart_pulseaudio(service)
    assert ["pulseaudio", "--kill"] not in service.calls

    daemon = Programs({"systemctl --user is-active --quiet pulseaudio.service": (3, ""),
                       "pulseaudio --kill": (0, ""), "pulseaudio --start": (0, "")})
    assert sysaudio.restart_pulseaudio(daemon)
    assert daemon.calls[-2:] == [["pulseaudio", "--kill"], ["pulseaudio", "--start"]]
    assert not sysaudio.restart_pulseaudio(Programs({}))
