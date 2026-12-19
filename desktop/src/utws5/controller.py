"""Die eine Stelle, die mit dem Gerät spricht.

Hält die GAIA-Sitzung, spiegelt den Gerätezustand in `state` und nimmt Änderungen entgegen.

Schreibbefehle werden pro Parameter zusammengefasst: Zieht man einen Regler, geht immer nur der
jeweils neueste Wert raus, statt dass sich Zwischenwerte stauen. Die Oberfläche wird sofort
aktualisiert (optimistisch), das Gerät folgt; EQ-Werte werden kurz danach zurückgelesen.

Jede Sitzung läuft in einem eigenen Thread; die öffentlichen Methoden dürfen aus jedem Thread
kommen. Zuhörer werden über `dispatch` benachrichtigt (in der App: im GTK-Hauptthread).
"""
from __future__ import annotations

import enum
import queue
import threading
import time
from collections import deque
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Callable

from . import gaia, names, peq
from .gaia import GaiaClient, GaiaCommandException, GaiaFrame, LinkError, LinkException
from .peq import PeqBand, PeqProfile
from .store import Dispatch, JsonStore, Observable, Settings, run_directly


class Connection(enum.Enum):
    DISCONNECTED = 0
    CONNECTING = 1
    CONNECTED = 2


@dataclass(frozen=True)
class EqSlot:
    """Ein User-Preset im Verstärker (UserEq1 oder UserEq2), wie es zuletzt gelesen oder geschrieben wurde."""

    name: str
    # "plain": Klartext · "long": über den Namensspeicher verlängert · "unreadable": Langname defekt
    name_kind: str
    bands: tuple[PeqBand, ...]
    master_gain: float

    def as_profile(self, source: str | None = None) -> PeqProfile:
        return PeqProfile(name=self.name, preamp=self.master_gain, bands=self.bands, source=source).normalized()

    def same_curve(self, profile: PeqProfile) -> bool:
        wanted = profile.normalized()
        return self.bands == wanted.bands and self.master_gain == wanted.preamp


@dataclass(frozen=True)
class DeviceState:
    """Was die App vom Gerät weiß. None heißt: noch nicht gelesen oder vom Gerät nicht beantwortet."""

    connection: Connection = Connection.DISCONNECTED
    # Grund des letzten gescheiterten oder abgebrochenen Verbindungsversuchs.
    error: LinkError | None = None
    # Der Verstärker startet nach einer Codec-Änderung neu; die App verbindet von selbst wieder.
    restarting: bool = False
    name: str | None = None
    battery_left: int | None = None
    battery_right: int | None = None
    # 0 = aus, 1..16 = Durchhörpegel.
    ambient_level: int | None = None
    media_volume: int | None = None
    tone_volume: int | None = None
    call_volume: int | None = None
    # −12..+12 dB; negativ hebt links an, positiv rechts.
    balance: int | None = None
    leds_enabled: bool | None = None
    # 0 = nie.
    idle_off_minutes: int | None = None
    button_scheme: int | None = None
    # Index in gaia.DAC_FILTERS.
    dac_filter: int | None = None
    # gaia.PROMPT_ENGLISH oder gaia.PROMPT_CHINESE.
    prompt_language: int | None = None
    # Bitmasken nach gaia.CODEC_BITS; `codecs_extra` ist das ungeklärte zweite Byte von cc29.
    codecs_supported: int | None = None
    codecs_enabled: int | None = None
    codecs_extra: int | None = None
    # Wert von cc2a, siehe gaia.ACTIVE_CODECS; 0 = noch kein Stream.
    active_codec: int | None = None

    eq_enabled: bool | None = None
    # 0..6 feste Presets, 7 = UserEq1, 8 = UserEq2, 9 = UserEq3 (Namensspeicher).
    eq_preset: int | None = None
    # 2 = lange Namen eingerichtet (NameExt2), 1 = altes Format, 0 = nicht eingerichtet.
    names_scheme: int | None = None
    slots: tuple[EqSlot | None, EqSlot | None] = (None, None)
    # Noch nicht gesendete Schreibbefehle.
    pending_writes: int = 0

    @property
    def is_connected(self) -> bool:
        return self.connection == Connection.CONNECTED

    @property
    def active_slot(self) -> int | None:
        """Index des aktiven User-Slots (0 oder 1) – None, wenn ein festes Preset aktiv ist."""
        if self.eq_preset is None:
            return None
        slot = self.eq_preset - gaia.FIRST_USER_PRESET
        return slot if 0 <= slot < gaia.EQ_SLOTS else None


class _Session:
    def __init__(self) -> None:
        self.events: queue.Queue = queue.Queue()
        self.cancelled = threading.Event()
        self.client: GaiaClient | None = None
        self.thread: threading.Thread | None = None
        self.checking = False
        self.missed = 0

    def cancel(self) -> None:
        self.cancelled.set()
        client = self.client
        if client is not None:
            client.close()
        self.events.put(None)


class _DeviceNames:
    """Zugriff des Namens-Codecs auf den Verstärker (siehe names.NameIo)."""

    def __init__(self, controller: "Utws5Controller", client: GaiaClient) -> None:
        self._controller = controller
        self._client = client

    def read_name(self, slot: int) -> bytes | None:
        payload = self._controller._command(self._client, gaia.GET_EQ_PRESET_NAME, bytes((slot,)))
        if payload is None or not payload or payload[0] != slot:
            return None
        return payload[1:1 + gaia.PRESET_NAME_BYTES].split(b"\0")[0]

    def read_band(self, slot: int, band: int):
        payload = self._controller._command(self._client, gaia.GET_EQ_BAND, bytes((slot, band)))
        return peq.decode_raw_band(payload) if payload is not None else None

    def write_name(self, slot: int, field: bytes) -> bool:
        payload = bytes((slot,)) + field.ljust(gaia.PRESET_NAME_BYTES, b"\0")[:gaia.PRESET_NAME_BYTES]
        return self._controller._command(self._client, gaia.SET_EQ_PRESET_NAME, payload) is not None

    def write_band(self, slot: int, band: int, values) -> bool:
        ok = self._controller._command(self._client, gaia.SET_EQ_BAND, peq.encode_raw_band(slot, band, values)) is not None
        time.sleep(Utws5Controller.WRITE_SPACING_S)
        return ok


class Utws5Controller(Observable):
    RETRY_DELAY_S = 1.5
    WRITE_SPACING_S = 0.030
    EQ_STATUS_DELAY_S = 0.4
    BATTERY_POLL_S = 60.0
    # So lange wird nach einer Codec-Änderung auf den neu gestarteten Verstärker gewartet.
    RESTART_WAIT_S = 45.0
    LOG_LINES = 300
    _REFRESH_KEY = "refresh"

    def __init__(
        self,
        settings: JsonStore[Settings],
        transport_for: Callable[[Settings], gaia.GaiaTransport],
        dispatch: Dispatch = run_directly,
    ) -> None:
        super().__init__(dispatch)
        self._settings = settings
        self._transport_for = transport_for
        self._lock = threading.RLock()
        self._state = DeviceState()
        self._session: _Session | None = None
        self._writes: dict[object, Callable[[GaiaClient], None]] = {}
        self._eq_status_timer: threading.Timer | None = None
        # EQ-Werte, die seit der letzten Prüfung geschrieben wurden: (slot, Bandindex) bzw. (slot, "gain").
        self._touched: set[tuple[int, object]] = set()
        # Nach cc28: (gewünschte Maske, Zeitpunkt, bis zu dem auf den Neustart gewartet wird).
        self._restart: tuple[int, float] | None = None
        # Nach Ausschalten / Kopplungs-Reset: Das Ende der Verbindung ist dann kein Fehler.
        self._goodbye: str | None = None
        self._log: deque[str] = deque(maxlen=self.LOG_LINES)
        self._log_version = 0
        # Meldungen für die Oberfläche: (Ereignis, Angaben). Läuft über `dispatch`.
        self.on_event: Callable[[str, dict], None] = lambda event, details: None

    # ----------------------------------------------------------------------- Zustand

    @property
    def state(self) -> DeviceState:
        return self._state

    def _update(self, **changes) -> None:
        with self._lock:
            new = replace(self._state, **changes)
            if new == self._state:
                return
            self._state = new
        self._notify()

    def _update_slot(self, slot: int, **changes) -> None:
        with self._lock:
            current = self._state.slots[slot]
            if current is None:
                return
            slots = list(self._state.slots)
            slots[slot] = replace(current, **changes)
            new = replace(self._state, slots=tuple(slots))
            if new == self._state:
                return
            self._state = new
        self._notify()

    def _emit_event(self, event: str, **details) -> None:
        self._dispatch(lambda: self.on_event(event, details))

    @property
    def log(self) -> list[str]:
        """Die letzten Frames in beiden Richtungen, als Hex – für die Protokollansicht."""
        with self._lock:
            return list(self._log)

    @property
    def log_version(self) -> int:
        return self._log_version

    def clear_log(self) -> None:
        with self._lock:
            self._log.clear()
            self._log_version += 1
        self._notify()

    def _trace(self, line: str) -> None:
        stamp = datetime.now().strftime("%H:%M:%S.%f")[:-3]
        with self._lock:
            self._log.append(f"{stamp}  {line}")
            self._log_version += 1
        self._notify()

    # -------------------------------------------------------------------- Verbindung

    def connect(self, retries: int = 0, _deadline: float | None = None) -> bool:
        """Startet eine Sitzung, falls keine läuft.

        `retries`: zusätzliche Versuche; direkt nach dem Bluetooth-Verbinden ist RFCOMM oft noch
        nicht bereit. Liefert False, wenn kein Gerät gewählt ist.
        """
        with self._lock:
            if self._session is not None and not self._session.cancelled.is_set():
                return True
            config = self._settings.value
            if config.device_address is None:
                self._state = replace(self._state, error=LinkError.NO_DEVICE)
                self._notify()
                return False
            self._state = DeviceState(connection=Connection.CONNECTING, name=config.device_name, restarting=self._restart is not None)
            self._writes.clear()
            self._touched.clear()
            self._goodbye = None
            session = _Session()
            self._session = session
            session.thread = threading.Thread(target=self._run_session, args=(session, config, retries, _deadline),
                                              name="utws5-session", daemon=True)
            session.thread.start()
        self._notify()
        return True

    def disconnect(self) -> None:
        self._restart = None
        session = self._session
        if session is not None:
            session.cancel()

    def shutdown(self, timeout: float = 2.0) -> None:
        """Trennt und wartet kurz, bis der Socket wirklich zu ist (beim Beenden)."""
        session = self._session
        self.disconnect()
        if session is not None and session.thread is not None and session.thread is not threading.current_thread():
            session.thread.join(timeout)

    def _run_session(self, session: _Session, config: Settings, retries: int, deadline: float | None) -> None:
        failure: LinkError | None = None
        try:
            attempt = 0
            while True:
                transport = self._transport_for(config)
                client = GaiaClient(transport, self._trace, on_notification=lambda frame: session.events.put(frame))
                session.client = client
                if session.cancelled.is_set():
                    client.close()
                    return
                try:
                    client.open()
                    break
                except LinkException:
                    client.close()
                    if session.cancelled.is_set():
                        return
                    if attempt >= retries and not (deadline is not None and time.monotonic() < deadline):
                        raise
                    attempt += 1
                    if session.cancelled.wait(self.RETRY_DELAY_S):
                        return

            # Der Handshake kommt vom GAIA-Kern; ob auch der FiiO-Teil antwortet, zeigt erst cc05.
            battery = client.ready_check()
            if battery is None:
                if session.cancelled.is_set() or client.closed.is_set():
                    raise LinkException(LinkError.LINK_LOST)
                raise LinkException(LinkError.NOT_RESPONDING)
            self._absorb(gaia.GET_BATTERY, battery)

            self._read_basics(client)
            if session.cancelled.is_set():
                return
            if client.closed.is_set():
                raise LinkException(LinkError.LINK_LOST)
            self._update(connection=Connection.CONNECTED, error=None, restarting=False)
            self._finish_restart()
            self._apply_ambient_preference(client)
            self._read_eq(client)
            # Was während des Auslesens eingestellt wurde, steht schon in der Warteschlange.
            session.events.put(True)

            # Wenn der Leser das Ende des Stroms sieht, die Schleife unten wecken.
            threading.Thread(target=lambda: (client.closed.wait(), session.events.put(None)), daemon=True).start()

            next_battery = time.monotonic() + self.BATTERY_POLL_S
            while not session.cancelled.is_set():
                if client.closed.is_set():
                    failure = LinkError.LINK_LOST
                    break
                try:
                    event = session.events.get(timeout=max(0.0, next_battery - time.monotonic()))
                except queue.Empty:
                    event = None
                    next_battery = time.monotonic() + self.BATTERY_POLL_S
                    self._read(client, gaia.GET_BATTERY)
                if isinstance(event, GaiaFrame):
                    self._on_notification(event)
                elif event is True:
                    self._drain_writes(session, client)
        except LinkException as e:
            if not session.cancelled.is_set():
                failure = e.reason
        finally:
            if session.client is not None:
                session.client.close()
            session.cancelled.set()
            reconnect_until: float | None = None
            with self._lock:
                # Wurde inzwischen schon neu verbunden, gehört der Zustand der neuen Sitzung.
                if self._session is session:
                    self._session = None
                    self._writes.clear()
                    restart, goodbye = self._restart, self._goodbye
                    self._goodbye = None
                    if goodbye is not None:
                        failure = None
                    if restart is not None and failure != LinkError.NOT_RESPONDING and time.monotonic() < restart[1]:
                        reconnect_until = restart[1]
                        self._state = DeviceState(connection=Connection.CONNECTING, restarting=True, name=self._state.name)
                    else:
                        self._restart = None
                        self._state = DeviceState(connection=Connection.DISCONNECTED, error=failure, name=self._state.name)
                        if restart is not None:
                            self._emit_event("codecs", ok=False, reason="timeout")
                    if goodbye is not None:
                        self._emit_event(goodbye)
                    elif failure == LinkError.NOT_RESPONDING:
                        self._emit_event("not_responding")
            self._notify()
            if reconnect_until is not None:
                time.sleep(min(1.0, self.RETRY_DELAY_S))
                if self._restart is not None:
                    self.connect(_deadline=reconnect_until)

    def _read_basics(self, client: GaiaClient) -> None:
        self._read_name(client)
        for command_id in (
            gaia.GET_AMBIENT,
            gaia.GET_MEDIA_VOLUME, gaia.GET_TONE_VOLUME, gaia.GET_CALL_VOLUME, gaia.GET_BALANCE,
            gaia.GET_EQ_ENABLED, gaia.GET_EQ_PRESET,
            gaia.GET_LEDS, gaia.GET_IDLE_OFF, gaia.GET_BUTTON_SCHEME,
            gaia.GET_DAC_FILTER, gaia.GET_PROMPT_LANGUAGE,
            gaia.GET_SUPPORTED_CODECS, gaia.GET_CODECS, gaia.GET_ACTIVE_CODEC,
        ):
            self._read(client, command_id)

    def _read_everything(self, client: GaiaClient) -> None:
        self._read(client, gaia.GET_BATTERY)
        self._read_basics(client)
        self._read_eq(client)

    def _finish_restart(self) -> None:
        """Nach dem Neustart wegen cc28: Hat der Verstärker die Codec-Auswahl übernommen?"""
        restart = self._restart
        if restart is None:
            return
        self._restart = None
        self._emit_event("codecs", ok=self._state.codecs_enabled == restart[0], reason="readback")

    def _apply_ambient_preference(self, client: GaiaClient) -> None:
        """Das Gerät fällt nach jedem Aus-/Einschalten auf Pegel 8 zurück.

        Beim ersten Kontakt wird der Gerätezustand übernommen; sobald in der App etwas eingestellt
        wurde, gilt der Wunsch der App.
        """
        config = self._settings.value
        current = self._state.ambient_level
        if current is None:
            return
        if not config.ambient_configured:
            self._settings.update(lambda s: replace(
                s,
                ambient_enabled=current > 0,
                ambient_level=current if current > 0 else s.ambient_level,
                ambient_configured=True,
            ))
            return
        if not config.auto_reapply:
            return
        wanted = config.ambient_level if config.ambient_enabled else 0
        if wanted != current and self._command(client, gaia.SET_AMBIENT, bytes((wanted,))) is not None:
            self._update(ambient_level=wanted)

    # ------------------------------------------------------------------------- Lesen

    def _command(self, client: GaiaClient, command_id: int, payload: bytes = b"") -> bytes | None:
        """Führt einen Befehl aus; lehnt das Gerät ab oder antwortet nicht, gibt es None statt eines Abbruchs."""
        try:
            return client.request(command_id, payload)
        except GaiaCommandException as e:
            self._trace(f"!!  {e}")
            if e.timeout:
                self._answer_missing(client)
            return None

    def _answer_missing(self, client: GaiaClient) -> None:
        """Eine Antwort blieb aus: prüfen, ob der Verstärker noch auf FiiO-Befehle reagiert.

        Wenn nicht, wird nichts mehr gesendet und die Sitzung endet. Wenn doch, kann der Verstärker
        inzwischen einen anderen Stand haben (im Test einmal beobachtet) – also alles neu lesen.
        """
        session = self._session
        if session is None or session.checking or client.closed.is_set():
            return
        session.checking = True
        try:
            if client.ready_check() is None:
                if client.closed.is_set():
                    raise LinkException(LinkError.LINK_LOST)
                raise LinkException(LinkError.NOT_RESPONDING)
            session.missed += 1
            if session.missed <= 2:
                self._post(self._REFRESH_KEY, self._read_everything, even_if_connecting=True)
        finally:
            session.checking = False

    def _read(self, client: GaiaClient, command_id: int) -> None:
        payload = self._command(client, command_id)
        if payload is not None:
            self._absorb(command_id, payload)

    def _read_name(self, client: GaiaClient) -> None:
        # Antwort: ff <länge> <name…> ff, vom Gerät auf mehrere Frames verteilt.
        try:
            raw = client.request(gaia.GET_NAME, is_complete=lambda d: len(d) >= 2 and len(d) >= 2 + d[1])
        except GaiaCommandException:
            return
        name = raw[2:2 + raw[1]].decode("utf-8", errors="replace").strip()
        if name:
            self._update(name=name)
            self._settings.update(lambda s: replace(s, device_name=name))

    def _read_slot(self, client: GaiaClient, io: _DeviceNames, slot: int, scheme: int) -> EqSlot | None:
        name = names.read(io, slot, scheme)
        bands: list[PeqBand] = []
        for index in range(gaia.EQ_BANDS):
            payload = self._command(client, gaia.GET_EQ_BAND, bytes((slot, index)))
            decoded = peq.decode_band(payload) if payload is not None else None
            if decoded is None:
                return None
            bands.append(decoded[1].normalized())
        payload = self._command(client, gaia.GET_EQ_MASTER_GAIN, bytes((slot,)))
        master = peq.decode_master_gain(payload) if payload is not None else None
        if name is None or master is None:
            return None
        return EqSlot(name=name.text, name_kind=name.kind, bands=tuple(bands), master_gain=master)

    def _read_eq(self, client: GaiaClient) -> None:
        io = _DeviceNames(self, client)
        scheme = names.scheme(io)
        slots = tuple(self._read_slot(client, io, slot, scheme or 0) for slot in range(gaia.EQ_SLOTS))
        with self._lock:
            self._touched.clear()
        self._update(names_scheme=scheme, slots=slots)

    def _absorb(self, command_id: int, payload: bytes) -> None:
        """Überträgt eine GET-Antwort oder Notification in den Zustand."""
        if not payload:
            return
        first = payload[0]
        if command_id == gaia.GET_BATTERY:
            if len(payload) >= 2:
                self._update(
                    battery_left=first if first <= 100 else None,
                    battery_right=payload[1] if payload[1] <= 100 else None,
                )
        elif command_id == gaia.GET_AMBIENT:
            self._update(ambient_level=min(first, gaia.AMBIENT_MAX))
        elif command_id == gaia.GET_MEDIA_VOLUME:
            self._update(media_volume=first)
        elif command_id == gaia.GET_TONE_VOLUME:
            self._update(tone_volume=first)
        elif command_id == gaia.GET_CALL_VOLUME:
            self._update(call_volume=first)
        elif command_id == gaia.GET_BALANCE:
            if len(payload) >= 2:
                amount = min(payload[1], gaia.BALANCE_MAX)
                self._update(balance=-amount if first == 0 else amount)
        elif command_id == gaia.GET_EQ_ENABLED:
            self._update(eq_enabled=first != 0)
        elif command_id == gaia.GET_EQ_PRESET:
            self._update(eq_preset=first)
        elif command_id == gaia.GET_LEDS:
            self._update(leds_enabled=first != 0)
        elif command_id == gaia.GET_IDLE_OFF:
            self._update(idle_off_minutes=first)
        elif command_id == gaia.GET_BUTTON_SCHEME:
            self._update(button_scheme=first)
        elif command_id == gaia.GET_DAC_FILTER:
            self._update(dac_filter=first)
        elif command_id == gaia.GET_PROMPT_LANGUAGE:
            self._update(prompt_language=first)
        elif command_id == gaia.GET_SUPPORTED_CODECS:
            self._update(codecs_supported=first & gaia.CODEC_MASK)
        elif command_id == gaia.GET_CODECS:
            self._update(codecs_enabled=first & gaia.CODEC_MASK, codecs_extra=payload[1] if len(payload) > 1 else None)
        elif command_id == gaia.GET_ACTIVE_CODEC:
            self._update(active_codec=first)

    def _on_notification(self, frame: GaiaFrame) -> None:
        if frame.vendor != gaia.VENDOR_FIIO or frame.command & 0xFF00 != gaia.RESPONSE:
            return
        command_id = frame.command & 0xFF
        self._absorb(command_id, frame.payload)
        if command_id == gaia.GET_AMBIENT and frame.payload:
            self._on_ambient_changed_on_device(frame.payload[0])

    def _on_ambient_changed_on_device(self, level: int) -> None:
        """Der Hardware-Knopf (links 3×) hat umgeschaltet: aus, oder an mit Standardpegel 8."""
        config = self._settings.value
        if level == 0:
            self._settings.update(lambda s: replace(s, ambient_enabled=False, ambient_configured=True))
        else:
            self._settings.update(lambda s: replace(s, ambient_enabled=True, ambient_configured=True))
            if config.button_remap and level == gaia.AMBIENT_BUTTON_LEVEL and config.ambient_level != level:
                self._send_ambient(config.ambient_level)

    # --------------------------------------------------------------------- Schreiben

    def _post(self, key: object, operation: Callable[[GaiaClient], None], even_if_connecting: bool = False) -> bool:
        with self._lock:
            session = self._session
            if session is None or not (self._state.is_connected or even_if_connecting):
                return False
            self._writes[key] = operation
            self._state = replace(self._state, pending_writes=len(self._writes))
        self._notify()
        session.events.put(True)
        return True

    def _set(self, command_id: int, value: int) -> None:
        self._post(command_id, lambda client: self._command(client, command_id, bytes((value,))))

    def _drain_writes(self, session: _Session, client: GaiaClient) -> None:
        while not session.cancelled.is_set() and not client.closed.is_set():
            with self._lock:
                if not self._writes:
                    break
                key = next(iter(self._writes))
                operation = self._writes.pop(key)
            operation(client)
            with self._lock:
                count = len(self._writes)
            self._update(pending_writes=count)
            # Ob die Firmware jeden Wert sofort in den Flash schreibt, ist unbekannt. Der kleine
            # Abstand begrenzt die Schreibrate beim Ziehen, ohne dass es träge wirkt.
            session.cancelled.wait(self.WRITE_SPACING_S)

    def set_ambient_level(self, level: int) -> None:
        """Wunschpegel 1..16 setzen; schaltet Ambient ein."""
        wanted = max(1, min(gaia.AMBIENT_MAX, int(level)))
        self._settings.update(lambda s: replace(s, ambient_level=wanted, ambient_enabled=True, ambient_configured=True))
        self._send_ambient(wanted)

    def set_ambient_enabled(self, enabled: bool) -> None:
        """Ambient ein-/ausschalten. Aus ist Pegel 0, ein ist der gespeicherte Wunschpegel."""
        config = self._settings.update(lambda s: replace(s, ambient_enabled=enabled, ambient_configured=True))
        self._send_ambient(config.ambient_level if enabled else 0)

    def _send_ambient(self, level: int) -> None:
        if self._state.is_connected:
            self._update(ambient_level=level)
        self._set(gaia.SET_AMBIENT, level)

    def set_media_volume(self, value: int) -> None:
        value = max(0, min(gaia.VOLUME_MAX, int(value)))
        self._update(media_volume=value)
        self._set(gaia.SET_MEDIA_VOLUME, value)

    def set_tone_volume(self, value: int) -> None:
        value = max(0, min(gaia.VOLUME_MAX, int(value)))
        self._update(tone_volume=value)
        self._set(gaia.SET_TONE_VOLUME, value)

    def set_call_volume(self, value: int) -> None:
        value = max(0, min(gaia.VOLUME_MAX, int(value)))
        self._update(call_volume=value)
        self._set(gaia.SET_CALL_VOLUME, value)

    def set_balance(self, value: int) -> None:
        """−12..+12 dB: negativ hebt die linke Seite an, positiv die rechte. Abgesenkt wird nie."""
        value = max(-gaia.BALANCE_MAX, min(gaia.BALANCE_MAX, int(value)))
        self._update(balance=value)
        payload = bytes((0 if value <= 0 else 1, abs(value)))
        self._post(gaia.SET_BALANCE, lambda client: self._command(client, gaia.SET_BALANCE, payload))

    def set_leds_enabled(self, enabled: bool) -> None:
        self._update(leds_enabled=enabled)
        self._set(gaia.SET_LEDS, 1 if enabled else 0)

    def set_idle_off_minutes(self, minutes: int) -> None:
        value = max(0, min(gaia.IDLE_OFF_MAX_MINUTES, int(minutes)))
        self._update(idle_off_minutes=value)
        self._set(gaia.SET_IDLE_OFF, value)

    def set_dac_filter(self, index: int) -> None:
        if 0 <= index < len(gaia.DAC_FILTERS):
            self._update(dac_filter=index)
            self._set(gaia.SET_DAC_FILTER, index)

    def set_prompt_language(self, language: int) -> None:
        if language in (gaia.PROMPT_ENGLISH, gaia.PROMPT_CHINESE):
            self._update(prompt_language=language)
            self._set(gaia.SET_PROMPT_LANGUAGE, language)

    def set_codecs(self, mask: int) -> bool:
        """Schreibt die Auswahl der Zusatz-Codecs. Der Verstärker startet danach neu – nur nach Rückfrage aufrufen."""
        supported = self._state.codecs_supported
        if supported is None:
            return False
        mask &= supported & gaia.CODEC_MASK

        def operation(client: GaiaClient) -> None:
            if self._command(client, gaia.SET_CODECS, bytes((mask,))) is None:
                self._emit_event("codecs", ok=False, reason="rejected")
                return
            self._restart = (mask, time.monotonic() + self.RESTART_WAIT_S)
            self._update(restarting=True, codecs_enabled=mask)

        return self._post(gaia.SET_CODECS, operation)

    def power_off(self) -> bool:
        """Schaltet den Verstärker aus (cc09 03). Nur nach Rückfrage aufrufen."""
        return self._post(gaia.SHUTDOWN, lambda client: self._say_goodbye(client, gaia.SHUTDOWN, "powered_off"))

    def reset_pairing(self) -> bool:
        """Löscht ALLE Kopplungen des Verstärkers (cc07). Nur nach ausdrücklicher Rückfrage aufrufen."""
        return self._post(gaia.RESET_PAIRING, lambda client: self._say_goodbye(client, gaia.RESET_PAIRING, "pairing_reset"))

    def _say_goodbye(self, client: GaiaClient, command_id: int, event: str) -> None:
        try:
            client.destructive(command_id)
        except GaiaCommandException as e:
            self._trace(f"!!  {e}")
            self._emit_event("action_failed")
            return
        self._goodbye = event

    # ---------------------------------------------------------------------------- EQ

    @property
    def eq_writable(self) -> bool:
        """Ist der EQ am Gerät aus, geht kein EQ-Wert raus.

        Am echten UTWS5 beobachtet: Die Firmware schaltet den EQ von selbst ein, sobald ein Band
        geschrieben wird – ein ausgeschalteter EQ wäre nach der ersten Reglerbewegung also wieder
        an, ohne dass es jemand wollte.
        """
        return self._state.is_connected and self._state.eq_enabled is not False

    def set_eq_enabled(self, enabled: bool) -> None:
        self._update(eq_enabled=enabled)
        self._set(gaia.SET_EQ_ENABLED, 1 if enabled else 0)

    def set_eq_preset(self, preset: int) -> bool:
        """Aktiviert ein Preset: 0..6 fest, 7 = UserEq1, 8 = UserEq2. UserEq3 (9) wird nie aktiviert."""
        if not 0 <= preset < gaia.NAME_STORE_PRESET or not self.eq_writable:
            return False
        if self._state.eq_preset == preset:
            return True
        self._update(eq_preset=preset)
        self._set(gaia.SET_EQ_PRESET, preset)
        self._schedule_eq_check()
        return True

    def write_band(self, slot: int, index: int, band: PeqBand) -> None:
        if not (0 <= slot < gaia.EQ_SLOTS and 0 <= index < gaia.EQ_BANDS) or not self.eq_writable:
            return
        normalized = band.normalized()
        with self._lock:
            current = self._state.slots[slot]
            if current is not None and current.bands[index] == normalized:
                return  # steht schon so im Gerät
            self._touched.add((slot, index))
        if current is not None:
            self._update_slot(slot, bands=current.bands[:index] + (normalized,) + current.bands[index + 1:])
        self._post(("band", slot, index), lambda client: self._command(client, gaia.SET_EQ_BAND, peq.encode_band(slot, index, normalized)))
        self._schedule_eq_check()

    def write_master_gain(self, slot: int, db: float) -> None:
        if not 0 <= slot < gaia.EQ_SLOTS or not self.eq_writable:
            return
        with self._lock:
            current = self._state.slots[slot]
            if current is not None and current.master_gain == db:
                return
            self._touched.add((slot, "gain"))
        self._update_slot(slot, master_gain=db)
        self._post(("gain", slot), lambda client: self._command(client, gaia.SET_EQ_MASTER_GAIN, peq.encode_master_gain(slot, db)))
        self._schedule_eq_check()

    def write_curve(self, slot: int, profile: PeqProfile) -> None:
        """Schreibt Bänder und Master-Gain eines Profils in den Slot. Erst der Master-Gain, damit nichts übersteuert."""
        normalized = profile.normalized()
        self.write_master_gain(slot, normalized.preamp)
        for index, band in enumerate(normalized.bands):
            self.write_band(slot, index, band)

    def load_slot(self, slot: int, profile: PeqProfile) -> bool:
        """Lädt ein Profil samt Namen in einen User-Slot, liest alles zurück und aktiviert den Slot."""
        if not 0 <= slot < gaia.EQ_SLOTS or not self.eq_writable:
            return False
        wanted = profile.normalized()

        def operation(client: GaiaClient) -> None:
            ok = self._command(client, gaia.SET_EQ_MASTER_GAIN, peq.encode_master_gain(slot, wanted.preamp)) is not None
            for index, band in enumerate(wanted.bands):
                ok = self._command(client, gaia.SET_EQ_BAND, peq.encode_band(slot, index, band)) is not None and ok
                time.sleep(self.WRITE_SPACING_S)
            io = _DeviceNames(self, client)
            scheme = names.scheme(io) or 0
            name_ok = names.write(io, slot, wanted.name, scheme) is not None
            stored = self._read_slot(client, io, slot, scheme)
            ok = ok and stored is not None and stored.same_curve(wanted)
            if ok:
                ok = self._command(client, gaia.SET_EQ_PRESET, bytes((gaia.FIRST_USER_PRESET + slot,))) is not None
            with self._lock:
                self._touched = {t for t in self._touched if t[0] != slot}
            slots = list(self._state.slots)
            slots[slot] = stored
            self._update(names_scheme=scheme, slots=tuple(slots))
            self._read(client, gaia.GET_EQ_PRESET)
            self._read(client, gaia.GET_EQ_ENABLED)
            self._emit_event("slot_loaded", slot=slot, ok=ok, name_ok=name_ok, profile_id=profile.id,
                             name=stored.name if stored is not None else wanted.name)

        return self._post(("load", slot), operation)

    def rename_slot(self, slot: int, text: str) -> bool:
        if not 0 <= slot < gaia.EQ_SLOTS or not self.eq_writable:
            return False

        def operation(client: GaiaClient) -> None:
            io = _DeviceNames(self, client)
            scheme = names.scheme(io) or 0
            stored = names.write(io, slot, text, scheme)
            if stored is None:
                # Zeigen, was jetzt wirklich im Verstärker steht.
                stored = names.read(io, slot, scheme)
            if stored is not None:
                self._update_slot(slot, name=stored.text, name_kind=stored.kind)
            self._update(names_scheme=scheme)
            self._emit_event("renamed", slot=slot, ok=stored is not None and stored.text == names.stored_text(text, scheme == 2),
                             name=stored.text if stored is not None else None)

        return self._post(("rename", slot), operation)

    def setup_long_names(self) -> bool:
        """Richtet UserEq3 als Namensspeicher ein (überschreibt UserEq3). Nur nach Rückfrage aufrufen."""
        if not self.eq_writable or self._state.eq_preset in (None, gaia.NAME_STORE_PRESET):
            return False

        def operation(client: GaiaClient) -> None:
            self._read(client, gaia.GET_EQ_PRESET)
            if self._state.eq_preset == gaia.NAME_STORE_PRESET:
                self._emit_event("names_ready", ok=False)
                return
            ok = names.initialize(_DeviceNames(self, client))
            self._read_eq(client)
            self._read(client, gaia.GET_EQ_ENABLED)
            self._emit_event("names_ready", ok=ok and self._state.names_scheme == 2)

        return self._post("names-setup", operation)

    def _schedule_eq_check(self) -> None:
        """Kurz nach dem letzten EQ-Schreibbefehl nachlesen, was wirklich gilt.

        Das Gerät meldet Änderungen am Ein/Aus-Status nicht von sich aus, und ob ein Wert
        angekommen ist, zeigt nur das Zurücklesen.
        """
        with self._lock:
            if self._eq_status_timer is not None:
                self._eq_status_timer.cancel()
            timer = threading.Timer(self.EQ_STATUS_DELAY_S, lambda: self._post("eq-check", self._check_eq))
            timer.daemon = True
            self._eq_status_timer = timer
            timer.start()

    def _check_eq(self, client: GaiaClient) -> None:
        self._read(client, gaia.GET_EQ_ENABLED)
        self._read(client, gaia.GET_EQ_PRESET)
        with self._lock:
            # Was noch in der Warteschlange steht, ist noch nicht geschrieben und wird später geprüft.
            waiting = {(key[1], key[2]) for key in self._writes if isinstance(key, tuple) and key[0] == "band"}
            waiting |= {(key[1], "gain") for key in self._writes if isinstance(key, tuple) and key[0] == "gain"}
            touched = self._touched - waiting
            self._touched &= waiting
        differs = False
        for slot, what in sorted(touched, key=str):
            current = self._state.slots[slot]
            if current is None:
                continue
            if what == "gain":
                payload = self._command(client, gaia.GET_EQ_MASTER_GAIN, bytes((slot,)))
                value = peq.decode_master_gain(payload) if payload is not None else None
                if value is not None and value != current.master_gain:
                    differs = True
                    self._update_slot(slot, master_gain=value)
            else:
                payload = self._command(client, gaia.GET_EQ_BAND, bytes((slot, what)))
                decoded = peq.decode_band(payload) if payload is not None else None
                if decoded is not None and decoded[1].normalized() != current.bands[what]:
                    differs = True
                    latest = self._state.slots[slot]
                    self._update_slot(slot, bands=latest.bands[:what] + (decoded[1].normalized(),) + latest.bands[what + 1:])
        if differs:
            self._emit_event("write_mismatch")

    def refresh(self) -> None:
        """Liest alles neu vom Gerät."""
        self._post(self._REFRESH_KEY, self._read_everything)
