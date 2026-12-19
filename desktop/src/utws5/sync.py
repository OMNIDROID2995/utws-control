"""Abgleich der Profil-Bibliothek mit anderen UTWS-Control-Apps im lokalen Netz.

Geräte mit demselben Sync-Code finden sich per DNS-SD (`_fiioctl-sync._tcp`) und tauschen ihre
ganze Bibliothek aus; je Profil gilt die jüngste Fassung, Löschungen werden als Vermerk
mitgeführt. Jede Nachricht ist mit einem aus dem Code abgeleiteten Schlüssel signiert
(HMAC-SHA256 über frische Zufallswerte beider Seiten) – ein Gerät ohne den Code kann weder
Profile einschleusen noch löschen. Verschlüsselt wird nicht; EQ-Kurven sind kein Geheimnis.

Protokoll (TCP, je eine JSON-Zeile):
    C→S  {"v":1,"id":…,"name":…,"nonce":…}
    S→C  {"v":1,"id":…,"name":…,"nonce":…}
    C→S  {"mac":HMAC(K,"c|nc|ns|body"),"body":"<Zustand>"}
    S→C  {"mac":HMAC(K,"s|nc|ns|body"),"body":"<zusammengeführter Zustand>"}   oder {"error":"auth"}
"""
from __future__ import annotations

import hashlib
import hmac
import json
import random
import secrets
import socket
import threading
import time
from dataclasses import dataclass, replace
from typing import Callable, Protocol

from .peq import PeqProfile, _round
from .store import TOMBSTONE_DAYS, Dispatch, Library, Observable, run_directly

SERVICE_TYPE = "_fiioctl-sync._tcp"
PROTOCOL_VERSION = 1
FORMAT = "utws5-peq-sync"
ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 10
MAX_LINE = 2 * 1024 * 1024
MAX_PROFILES = 500
MAX_NAME = 80
TIMEOUT_S = 10.0
# Zeitstempel aus der Zukunft (falsch gehende Uhr) würden sonst jede spätere Änderung überstimmen.
MAX_SKEW_MS = 5 * 60 * 1000
TOMBSTONE_MS = TOMBSTONE_DAYS * 24 * 60 * 60 * 1000


# ------------------------------------------------------------------------- Code, Schlüssel

def normalize_code(code: str | None) -> str | None:
    """Großbuchstaben, alles außerhalb des Alphabets entfernt; None, wenn es nicht genau zehn Zeichen sind."""
    cleaned = "".join(c for c in (code or "").upper() if c in ALPHABET)
    return cleaned if len(cleaned) == CODE_LENGTH else None


def generate_code() -> str:
    return "".join(secrets.choice(ALPHABET) for _ in range(CODE_LENGTH))


def format_code(code: str | None) -> str:
    cleaned = normalize_code(code)
    return f"{cleaned[:5]}-{cleaned[5:]}" if cleaned else ""


def derive_key(code: str) -> bytes:
    cleaned = normalize_code(code)
    if cleaned is None:
        raise ValueError("ungültiger Sync-Code")
    return hashlib.pbkdf2_hmac("sha256", cleaned.encode("ascii"), b"fiio-control-sync-v1", 120000, 32)


def group_tag(key: bytes) -> str:
    """Öffentliche Kennung der Gruppe: Geräte mit anderem Code werden gar nicht erst angesprochen."""
    return hmac.new(key, b"group", hashlib.sha256).hexdigest()[:12]


def sign(key: bytes, role: str, nonce_c: str, nonce_s: str, body: str) -> str:
    return hmac.new(key, f"{role}|{nonce_c}|{nonce_s}|{body}".encode("utf-8"), hashlib.sha256).hexdigest()


# --------------------------------------------------------------------------- Zusammenführen

class SyncError(Exception):
    """Der Partner hat etwas geschickt, das nicht zum Protokoll passt, oder der Code stimmt nicht."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def state_text(library: Library) -> str:
    return json.dumps({
        "format": FORMAT, "version": PROTOCOL_VERSION,
        "profiles": [p.to_dict() for p in library.profiles],
        "deleted": dict(library.deleted),
    }, ensure_ascii=False, separators=(",", ":"))


def parse_state(body: str, now_ms: int) -> Library:
    """Prüft und begrenzt, was der Partner geschickt hat."""
    try:
        data = json.loads(body)
        if not isinstance(data, dict) or data.get("format") != FORMAT or data.get("version") != PROTOCOL_VERSION:
            raise SyncError("format")
        items = data.get("profiles", [])
        deleted = data.get("deleted", {})
        if not isinstance(items, list) or not isinstance(deleted, dict) or len(items) > MAX_PROFILES or len(deleted) > 10 * MAX_PROFILES:
            raise SyncError("format")
        limit = now_ms + MAX_SKEW_MS
        profiles = []
        seen = set()
        for item in items:
            profile = PeqProfile.from_dict(item).normalized()
            if profile.id in seen or len(profile.id) > 100:
                continue
            seen.add(profile.id)
            name = " ".join(profile.name.split())[:MAX_NAME] or "Profil"
            source = profile.source[:MAX_NAME] if profile.source else None
            profiles.append(replace(profile, name=name, source=source, modified=max(0, min(profile.modified, limit))))
        tombstones = tuple(sorted((str(k)[:100], max(0, min(int(v), limit))) for k, v in deleted.items()))
        return Library(tuple(profiles), tombstones)
    except SyncError:
        raise
    except (ValueError, TypeError, KeyError, AttributeError) as e:
        raise SyncError("format") from e


def _tie_key(profile: PeqProfile) -> tuple[list[int], bytes]:
    """Entscheidet bei gleichem Zeitstempel – auf allen Plattformen gleich berechnet."""
    numbers = [_round(profile.preamp * 10)]
    for band in profile.bands:
        numbers += [int(band.type), band.freq, _round(band.gain * 10), _round(band.q * 100)]
    return numbers, profile.name.encode("utf-8")


def _newer(a: PeqProfile, b: PeqProfile) -> PeqProfile:
    if a.modified != b.modified:
        return a if a.modified > b.modified else b
    return a if _tie_key(a) >= _tie_key(b) else b


def merge(local: Library, remote: Library, now_ms: int) -> Library:
    """Je ID gilt das jüngste Profil, es sei denn, es wurde danach (oder gleichzeitig) gelöscht."""
    theirs = {p.id: p for p in remote.profiles}
    deleted: dict[str, int] = {}
    for profile_id, when in local.deleted + remote.deleted:
        deleted[profile_id] = max(when, deleted.get(profile_id, -1))

    result: list[PeqProfile] = []
    for mine in local.profiles:
        other = theirs.pop(mine.id, None)
        winner = _newer(mine, other) if other is not None else mine
        if deleted.get(winner.id, -1) >= winner.modified:
            continue
        deleted.pop(winner.id, None)
        result.append(winner)
    for other in sorted(theirs.values(), key=lambda p: (p.modified, p.id)):
        if deleted.get(other.id, -1) >= other.modified:
            continue
        deleted.pop(other.id, None)
        result.append(other)
    kept = tuple(sorted((k, v) for k, v in deleted.items() if v >= now_ms - TOMBSTONE_MS))
    return Library(tuple(result[:MAX_PROFILES]), kept)


# ------------------------------------------------------------------------------- Leitung

def _send_line(sock: socket.socket, data: dict) -> None:
    sock.sendall(json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n")


def _read_line(reader) -> dict:
    line = reader.readline(MAX_LINE + 1)
    if not line or len(line) > MAX_LINE or not line.endswith(b"\n"):
        raise SyncError("format")
    try:
        data = json.loads(line.decode("utf-8"))
    except ValueError as e:
        raise SyncError("format") from e
    if not isinstance(data, dict):
        raise SyncError("format")
    return data


def _hello(data: dict) -> tuple[str, str, str]:
    if data.get("error") == "version" or data.get("v") != PROTOCOL_VERSION:
        raise SyncError("version")
    peer_id, name, nonce = data.get("id"), data.get("name"), data.get("nonce")
    if not (isinstance(peer_id, str) and isinstance(nonce, str) and 16 <= len(nonce) <= 128 and 0 < len(peer_id) <= 100):
        raise SyncError("format")
    return peer_id, (name if isinstance(name, str) else "")[:MAX_NAME], nonce


@dataclass(frozen=True)
class Peer:
    id: str
    name: str
    host: str = ""
    port: int = 0
    # Wann zuletzt erfolgreich abgeglichen wurde (Sekunden seit 1970), None = noch nie.
    last_sync: float | None = None
    # "auth", "version", "format", "network" – oder None.
    problem: str | None = None
    # Gerade per DNS-SD sichtbar.
    present: bool = True


class Discovery(Protocol):
    def start(self, instance: str, port: int, txt: dict[str, str],
              on_found: Callable[[str, dict[str, str], str, int], None], on_lost: Callable[[str], None]) -> bool: ...

    def stop(self) -> None: ...


class SyncService(Observable):
    """Server, Erkennung und Abgleich. Die Bibliothek selbst gehört dem Aufrufer.

    `read()` liefert die aktuelle Bibliothek, `apply(transform)` ersetzt sie atomar und gibt das
    Ergebnis zurück.
    """

    CHANGE_DELAY_S = 1.5

    def __init__(self, read: Callable[[], Library], apply: Callable[[Callable[[Library], Library]], Library],
                 discovery: Discovery | None, dispatch: Dispatch = run_directly) -> None:
        super().__init__(dispatch)
        self._read = read
        self._apply = apply
        self._discovery = discovery
        self._lock = threading.RLock()
        self._key: bytes | None = None
        self._tag = ""
        self._id = ""
        self._name = ""
        self._server: socket.socket | None = None
        self._peers: dict[str, Peer] = {}
        self._instances: dict[str, str] = {}
        self._busy: set[str] = set()
        # Stand, den der Partner nach dem letzten Abgleich hat – spart Sitzungen ohne Neuigkeit.
        self._known: dict[str, str] = {}
        self._timer: threading.Timer | None = None
        self.running = False
        # Erkennung nicht verfügbar (z. B. Avahi läuft nicht).
        self.discovery_failed = False
        self.port = 0

    @property
    def foreign(self) -> int:
        """Anzahl der Geräte mit anderem Sync-Code in der Nähe."""
        with self._lock:
            return sum(1 for peer_id in self._instances.values() if peer_id == "")

    @property
    def peers(self) -> list[Peer]:
        with self._lock:
            return sorted(self._peers.values(), key=lambda p: p.name.lower())

    # --------------------------------------------------------------------- Lebenslauf

    def start(self, code: str, client_id: str, name: str) -> bool:
        self.stop()
        try:
            key = derive_key(code)
        except ValueError:
            return False
        with self._lock:
            self._key, self._tag, self._id, self._name = key, group_tag(key), client_id, name[:40]
            try:
                server = socket.create_server(("::", 0), family=socket.AF_INET6, dualstack_ipv6=True)
            except OSError:
                try:
                    server = socket.create_server(("0.0.0.0", 0))
                except OSError:
                    return False
            self._server = server
            self.port = server.getsockname()[1]
            self.running = True
        threading.Thread(target=self._accept_loop, args=(server,), name="sync-server", daemon=True).start()
        if self._discovery is not None:
            txt = {"v": str(PROTOCOL_VERSION), "id": client_id, "g": self._tag, "n": self._name}
            self.discovery_failed = not self._discovery.start(f"fc-{client_id[:8]}", self.port, txt, self._found, self._lost)
        self._notify()
        return True

    def stop(self) -> None:
        with self._lock:
            server, self._server = self._server, None
            was_running, self.running = self.running, False
            self._key = None
            self._peers.clear()
            self._instances.clear()
            self._known.clear()
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None
        if server is not None:
            try:
                server.close()
            except OSError:
                pass
        if was_running and self._discovery is not None:
            self._discovery.stop()
        if was_running:
            self._notify()

    # --------------------------------------------------------------------- Erkennung

    def _found(self, instance: str, txt: dict[str, str], host: str, port: int) -> None:
        peer_id = txt.get("id", "")
        with self._lock:
            if not self.running or not peer_id or peer_id == self._id or txt.get("v") != str(PROTOCOL_VERSION):
                return
            if txt.get("g") != self._tag:
                self._instances[instance] = ""
                self._notify()
                return
            self._instances[instance] = peer_id
            old = self._peers.get(peer_id)
            self._peers[peer_id] = replace(old or Peer(peer_id, ""), name=txt.get("n") or (old.name if old else "") or peer_id[:8],
                                           host=host, port=port, present=True)
        self._notify()
        # Kleine Zufallspause, damit zwei Geräte, die sich gleichzeitig sehen, nicht zugleich anfangen.
        self._later(random.uniform(0.2, 1.0), lambda: self.sync_with(peer_id))

    def _lost(self, instance: str) -> None:
        with self._lock:
            peer_id = self._instances.pop(instance, None)
            if peer_id and peer_id in self._peers:
                self._peers[peer_id] = replace(self._peers[peer_id], present=False)
        self._notify()

    @staticmethod
    def _later(delay: float, action: Callable[[], None]) -> None:
        timer = threading.Timer(delay, action)
        timer.daemon = True
        timer.start()

    # ----------------------------------------------------------------------- Abgleich

    def library_changed(self) -> None:
        """Die Bibliothek hat sich geändert: kurz warten (Regler werden gezogen), dann an alle Partner."""
        with self._lock:
            if not self.running:
                return
            if self._timer is not None:
                self._timer.cancel()
            self._timer = threading.Timer(self.CHANGE_DELAY_S, lambda: self.sync_all(only_if_news=True))
            self._timer.daemon = True
            self._timer.start()

    def sync_all(self, only_if_news: bool = False) -> None:
        digest = hashlib.sha256(state_text(self._read()).encode("utf-8")).hexdigest()
        for peer in self.peers:
            if peer.present and not (only_if_news and self._known.get(peer.id) == digest):
                threading.Thread(target=self.sync_with, args=(peer.id,), name="sync-client", daemon=True).start()

    def sync_with(self, peer_id: str) -> bool:
        """Eine Sitzung als Client. Blockiert; läuft in einem eigenen Thread."""
        with self._lock:
            peer, key = self._peers.get(peer_id), self._key
            if peer is None or key is None or not peer.present or peer_id in self._busy:
                return False
            self._busy.add(peer_id)
        problem: str | None = None
        try:
            with socket.create_connection((peer.host, peer.port), timeout=TIMEOUT_S) as sock:
                sock.settimeout(TIMEOUT_S)
                reader = sock.makefile("rb")
                nonce_c = secrets.token_hex(16)
                _send_line(sock, {"v": PROTOCOL_VERSION, "id": self._id, "name": self._name, "nonce": nonce_c})
                _server_id, _name, nonce_s = _hello(_read_line(reader))
                body = state_text(self._read())
                _send_line(sock, {"mac": sign(key, "c", nonce_c, nonce_s, body), "body": body})
                answer = _read_line(reader)
                if "error" in answer:
                    raise SyncError(str(answer["error"]) if answer["error"] in ("auth", "version") else "format")
                theirs = answer.get("body")
                if not isinstance(theirs, str) or not hmac.compare_digest(str(answer.get("mac", "")), sign(key, "s", nonce_c, nonce_s, theirs)):
                    raise SyncError("auth")
                self._merge_in(peer_id, theirs)
        except SyncError as e:
            problem = e.reason
        except (OSError, ValueError):
            problem = "network"
        finally:
            with self._lock:
                self._busy.discard(peer_id)
        self._finished(peer_id, problem)
        return problem is None

    def _merge_in(self, peer_id: str, body: str) -> Library:
        now = int(time.time() * 1000)
        remote = parse_state(body, now)
        merged = self._apply(lambda local: merge(local, remote, now))
        self._known[peer_id] = hashlib.sha256(state_text(merged).encode("utf-8")).hexdigest()
        return merged

    def _finished(self, peer_id: str, problem: str | None, name: str | None = None) -> None:
        with self._lock:
            peer = self._peers.get(peer_id)
            if peer is None:
                if not self.running:
                    return
                # Der Partner hat sich gemeldet, bevor die Erkennung ihn gezeigt hat.
                peer = Peer(peer_id, name or peer_id[:8], present=False)
            self._peers[peer_id] = replace(peer, name=name or peer.name, problem=problem,
                                           last_sync=time.time() if problem is None else peer.last_sync)
        self._notify()

    # ------------------------------------------------------------------------- Server

    def _accept_loop(self, server: socket.socket) -> None:
        while True:
            try:
                connection, _address = server.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(connection,), name="sync-session", daemon=True).start()

    def _serve(self, connection: socket.socket) -> None:
        key = self._key
        peer_id = name = None
        problem: str | None = None
        try:
            with connection:
                if key is None:
                    return
                connection.settimeout(TIMEOUT_S)
                reader = connection.makefile("rb")
                try:
                    peer_id, name, nonce_c = _hello(_read_line(reader))
                except SyncError as e:
                    _send_line(connection, {"error": e.reason})
                    return
                nonce_s = secrets.token_hex(16)
                _send_line(connection, {"v": PROTOCOL_VERSION, "id": self._id, "name": self._name, "nonce": nonce_s})
                message = _read_line(reader)
                body = message.get("body")
                if not isinstance(body, str) or not hmac.compare_digest(str(message.get("mac", "")), sign(key, "c", nonce_c, nonce_s, body)):
                    _send_line(connection, {"error": "auth"})
                    problem = "auth"
                    return
                merged = self._merge_in(peer_id, body)
                answer = state_text(merged)
                _send_line(connection, {"mac": sign(key, "s", nonce_c, nonce_s, answer), "body": answer})
        except SyncError as e:
            problem = e.reason
        except (OSError, ValueError):
            problem = "network"
        finally:
            # Unbekannte, die sich nicht ausweisen konnten, tauchen nicht in der Geräteliste auf.
            if peer_id is not None and (problem is None or peer_id in self._peers):
                self._finished(peer_id, problem, name)
