"""Hält die Audiokette des UTWS5 wach („Sprachoptimiertes Profil halten“).

Bei pausierter Wiedergabe suspendiert A2DP, die Firmware geht in den Sparmodus und das Durchhören
wird dumpf und leise. Ein unhörbar leises Rauschen (etwa −84 dBFS) verhindert das. Echte Stille
reicht nicht, die wird erkannt.

Abgespielt wird mit `pw-cat` (PipeWire) bzw. `pacat` (PulseAudio). Bewusst nicht mit GStreamer:
`pipewiresink` blockierte beim Anhalten für immer und legte außerdem den ganzen Ausgang still –
auch für alle anderen Programme kam dort kein Ton mehr an.

Das Rauschen liefert ein eigener Hilfsprozess (diese Datei als Skript), damit nichts davon die App
aufhalten kann. Stirbt die App, endet er von selbst, weil seine Eingabe schließt.
"""
from __future__ import annotations

import array
import ctypes
import os
import random
import shutil
import signal
import subprocess
import sys
import threading
import time

RATE = 48000
# ±2 von 32768: etwa −84 dBFS.
NOISE_PEAK = 2


def player_command(address: str, server: str, has_pw_cat: bool) -> list[str]:
    """Abspielbefehl für das Rauschen, gezielt auf den Bluetooth-Ausgang des Geräts.

    `server` ist die Ausgabe von `pactl info`; unter PipeWire steht dort „PulseAudio (on PipeWire …)“.
    """
    node = address.upper().replace(":", "_")
    if has_pw_cat and ("PipeWire" in server or not server):
        command = ["pw-cat", "--playback", "--raw", "--format", "s16", "--rate", str(RATE), "--channels", "2",
                   "--properties", '{ node.name = "utws-control-keepalive" node.description = "UTWS Control" media.name = "UTWS Control" }']
        return command + (["--target", f"bluez_output.{node}.1"] if node else []) + ["-"]
    command = ["pacat", "--playback", "--raw", "--format=s16le", f"--rate={RATE}", "--channels=2", "--client-name=UTWS Control"]
    return command + ([f"--device=bluez_sink.{node}.a2dp_sink"] if node else [])


class KeepAlive:
    # Endet der Hilfsprozess (z. B. Neustart von PipeWire), frühestens nach dieser Zeit neu starten.
    RESTART_DELAY_S = 5.0

    def __init__(self) -> None:
        self._process: subprocess.Popen | None = None
        self._started = 0.0
        self.available = any(shutil.which(tool) for tool in ("pw-cat", "pacat"))

    @property
    def running(self) -> bool:
        return self._process is not None and self._process.poll() is None

    def _command(self, address: str | None) -> list[str]:
        return [sys.executable, "-I", os.path.abspath(__file__), address or ""]

    def set_enabled(self, enabled: bool, address: str | None = None) -> None:
        if not enabled:
            self._stop()
            return
        if self.running or not self.available:
            return
        if self._process is not None:
            if time.monotonic() - self._started < self.RESTART_DELAY_S:
                return
            self._stop()
        self._started = time.monotonic()
        try:
            self._process = subprocess.Popen(self._command(address), stdin=subprocess.PIPE, stdout=subprocess.DEVNULL)
        except OSError:
            self._process = None

    def _stop(self) -> None:
        process, self._process = self._process, None
        if process is None:
            return
        process.kill()
        try:
            process.stdin.close()
            process.wait(1.0)
        except (OSError, subprocess.TimeoutExpired):
            pass


def _server() -> str:
    try:
        return subprocess.run(["pactl", "info"], capture_output=True, text=True, timeout=5, env={**os.environ, "LC_ALL": "C"}).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def _die_with_parent() -> None:
    ctypes.CDLL(None).prctl(1, signal.SIGKILL)  # PR_SET_PDEATHSIG


def _play(address: str) -> int:
    """Hilfsprozess: rauscht, bis die App die Eingabe schließt oder die Wiedergabe abbricht."""

    def watch_parent() -> None:
        while os.read(0, 64):
            pass
        os._exit(0)

    threading.Thread(target=watch_parent, daemon=True).start()
    noise = array.array("h", (random.randint(-NOISE_PEAK, NOISE_PEAK) for _ in range(RATE * 2 * 4)))
    if sys.byteorder == "big":
        noise.byteswap()
    data = noise.tobytes()
    command = player_command(address, _server(), shutil.which("pw-cat") is not None)
    try:
        # Aus dem Hauptthread starten: Das Signal an das Kind hängt an dem Thread, der es erzeugt hat.
        player = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, preexec_fn=_die_with_parent)
        while True:
            player.stdin.write(data)
    except OSError:
        return 1  # Abspieler beendet (z. B. Neustart der Audiodienste); die App startet neu


if __name__ == "__main__":
    os._exit(_play(sys.argv[1] if len(sys.argv) > 1 else ""))
