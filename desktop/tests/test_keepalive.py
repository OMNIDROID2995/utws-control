"""Der Hilfsprozess für das leise Rauschen muss sich immer beenden lassen (ohne echten Ton geprüft)."""
import sys
import time

from utws5.keepalive import KeepAlive, player_command


class Hanging(KeepAlive):
    """Ein Hilfsprozess, der auf nichts reagiert – wie ein blockiertes pipewiresink."""

    def __init__(self, code="import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(60)"):
        super().__init__()
        self.available = True
        self.code = code

    def _command(self, address):
        return [sys.executable, "-c", self.code]


def test_stop_never_blocks():
    keep = Hanging()
    keep.set_enabled(True)
    assert keep.running
    process = keep._process
    began = time.monotonic()
    keep.set_enabled(False)
    assert time.monotonic() - began < 1.0
    assert process.poll() is not None and not keep.running


def test_restarts_after_helper_died_but_not_in_a_loop():
    keep = Hanging("pass")
    keep.set_enabled(True)
    first = keep._process
    first.wait(10)
    keep.set_enabled(True)
    assert keep._process is first
    keep.RESTART_DELAY_S = 0
    keep.set_enabled(True)
    assert keep._process is not first
    keep.set_enabled(False)


def test_player_command_fits_the_audio_server():
    address = "aa:bb:cc:dd:ee:ff"
    pipewire = player_command(address, "Server Name: PulseAudio (on PipeWire 1.6.12)", True)
    assert pipewire[0] == "pw-cat" and "bluez_output.AA_BB_CC_DD_EE_FF.1" in pipewire
    # Reines PulseAudio: pw-cat kann trotzdem installiert sein, spielte dort aber ins Leere.
    pulse = player_command(address, "Server Name: pulseaudio", True)
    assert pulse[0] == "pacat" and "--device=bluez_sink.AA_BB_CC_DD_EE_FF.a2dp_sink" in pulse
