"""Abgleich der Bibliothek im lokalen Netz: Schlüssel, Zusammenführen und zwei Dienste über Loopback."""
import json
import socket
import time
from dataclasses import replace

import pytest

from utws5 import sync
from utws5.model import AppModel
from utws5.peq import PeqBand, PeqProfile, default_bands
from utws5.store import Library, profile_store

# Gemeinsame Testvektoren beider Plattformen (SPEC, Abschnitt 6).
CODE = "k7pq2-xm4wd"
KEY = "917374fe1e201420f048af1c447eb6605355fd9278de898487982e9c1bfefc80"
TAG = "6ffdbe131fdd"
NONCE_C = "00112233445566778899aabbccddeeff"
NONCE_S = "ffeeddccbbaa99887766554433221100"
BODY = '{"format":"utws5-peq-sync","version":1,"profiles":[],"deleted":{"a":1}}'
MAC_C = "111f20c9a9dd81f035562d04c1522b2001be703a797c6cc737b98e399b83f848"
MAC_S = "0fcf6cc68188192e0c5b459e634d4c68e96e2c6e335d7c23ae11d356174fda7f"
BODY2 = ('{"format":"utws5-peq-sync","version":1,"profiles":[{"id":"x","name":"Bässe ♪","preamp":-2.5,"bands":[],'
         '"source":null,"modified":1797681600000}],"deleted":{}}')
MAC_C2 = "195a563299d2e8961aaa3c34dd1fa168a4ad34cc95dea33beb6ef2b07b623aad"

NOW = 1_800_000_000_000
DAY = 24 * 60 * 60 * 1000


def until(condition, timeout=8.0):
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError("Bedingung nicht erreicht")
        time.sleep(0.02)


def profile(pid: str, name: str = "P", modified: int = 1000, gain: float = 0.0, preamp: float = 0.0) -> PeqProfile:
    bands = (replace(default_bands()[0], gain=gain),) + default_bands()[1:]
    return PeqProfile(name=name, id=pid, preamp=preamp, bands=bands, modified=modified)


# ------------------------------------------------------------------- Code und Schlüssel

def test_code_key_tag_and_macs_match_the_shared_vectors():
    assert sync.normalize_code(CODE) == "K7PQ2XM4WD"
    assert sync.format_code(CODE) == "K7PQ2-XM4WD"
    key = sync.derive_key(CODE)
    assert key.hex() == KEY
    assert sync.derive_key(" K7PQ2 xm4wd ") == key  # Schreibweise egal
    assert sync.group_tag(key) == TAG
    assert sync.sign(key, "c", NONCE_C, NONCE_S, BODY) == MAC_C
    assert sync.sign(key, "s", NONCE_C, NONCE_S, BODY) == MAC_S
    assert sync.sign(key, "c", NONCE_C, NONCE_S, BODY2) == MAC_C2  # Umlaute und ♪ gehen als UTF-8 ein


def test_codes_are_ten_characters_of_the_unambiguous_alphabet():
    assert sync.ALPHABET == "ABCDEFGHJKLMNPQRSTUVWXYZ23456789" and len(set(sync.ALPHABET)) == 32
    codes = {sync.generate_code() for _ in range(50)}
    assert len(codes) == 50
    assert all(len(code) == 10 and set(code) <= set(sync.ALPHABET) for code in codes)
    for bad in (None, "", "K7PQ2-XM4W", "K7PQ2-XM4WDD", "K7PQ2-XM4W0", "K7PQ2-XM4WI", "k7pq2_xm4w1"):
        assert sync.normalize_code(bad) is None and sync.format_code(bad) == ""
    with pytest.raises(ValueError):
        sync.derive_key("zu kurz")


def test_state_text_is_compact_json_and_survives_a_round_trip():
    library = Library((profile("x", "Bässe ♪", 1797681600000, gain=3.0, preamp=-2.5),), (("a", 1),))
    text = sync.state_text(library)
    assert text.startswith('{"format":"utws5-peq-sync","version":1,"profiles":[{"id":"x","name":"Bässe ♪","preamp":-2.5,"bands":[')
    assert text.endswith('"deleted":{"a":1}}') and " " not in text.replace("Bässe ♪", "") and "\\u" not in text
    assert sync.parse_state(text, 1797681600000) == library
    assert sync.state_text(Library()) == '{"format":"utws5-peq-sync","version":1,"profiles":[],"deleted":{}}'
    assert sync.parse_state(BODY, NOW) == Library((), (("a", 1),))


# ------------------------------------------------------------------------ Zusammenführen

def test_the_newer_version_of_a_profile_wins_in_both_directions():
    old, new = profile("a", "Alt", 1000, gain=1.0), profile("a", "Neu", 2000, gain=2.0)
    only_here, only_there = profile("b", "Hier", 5), profile("c", "Dort", 7)
    left = sync.merge(Library((old, only_here)), Library((new, only_there)), NOW)
    right = sync.merge(Library((new, only_there)), Library((old, only_here)), NOW)
    assert {p.id: p for p in left.profiles} == {p.id: p for p in right.profiles} == {"a": new, "b": only_here, "c": only_there}
    # Die eigene Reihenfolge bleibt, Neues kommt hinten an.
    assert [p.id for p in left.profiles] == ["a", "b", "c"] and [p.id for p in right.profiles] == ["a", "c", "b"]
    assert left.deleted == right.deleted == ()


def test_a_tie_is_decided_the_same_way_on_both_sides():
    quiet, loud = profile("a", "Gleich", 1000, gain=1.0), profile("a", "Gleich", 1000, gain=2.0)
    assert sync.merge(Library((quiet,)), Library((loud,)), NOW).profiles == sync.merge(Library((loud,)), Library((quiet,)), NOW).profiles == (loud,)
    # Gleiche Kurve, anderer Name: der Name entscheidet (als UTF-8-Bytes).
    a, z = profile("a", "Anna", 1000), profile("a", "Zoë", 1000)
    assert sync.merge(Library((a,)), Library((z,)), NOW).profiles == sync.merge(Library((z,)), Library((a,)), NOW).profiles == (z,)
    # Der Preamp steht vorn im Schlüssel.
    low, high = profile("a", "x", 1000, preamp=-3.0), profile("a", "x", 1000, preamp=-1.0)
    assert sync.merge(Library((low,)), Library((high,)), NOW).profiles == (high,)


def test_a_deletion_wins_unless_the_profile_was_changed_afterwards():
    kept = profile("a", "Danach geändert", 2001)
    gone_same, gone_older = profile("b", "Gleichzeitig", 2000), profile("c", "Davor", 1999)
    local = Library((kept, gone_same, gone_older))
    remote = Library((), (("a", 2000), ("b", 2000), ("c", 2000)))
    for merged in (sync.merge(local, remote, 3000), sync.merge(remote, local, 3000)):
        assert merged.profiles == (kept,)
        # Der Vermerk für das wiederbelebte Profil verschwindet, die anderen bleiben.
        assert merged.deleted == (("b", 2000), ("c", 2000))
    # Von zwei Löschvermerken gilt der spätere.
    assert sync.merge(Library((), (("b", 10),)), Library((), (("b", 30),)), 40).deleted == (("b", 30),)


def test_old_tombstones_are_dropped_after_180_days():
    assert sync.TOMBSTONE_MS == 180 * DAY
    fresh, stale = ("a", NOW - 179 * DAY), ("b", NOW - 181 * DAY)
    merged = sync.merge(Library((), (fresh,)), Library((), (stale,)), NOW)
    assert merged.deleted == (fresh,)


def test_incoming_times_are_clamped_to_five_minutes_ahead():
    limit = NOW + 5 * 60 * 1000
    body = sync.state_text(Library(
        (profile("a", "Zukunft", NOW + DAY), profile("b", "Jetzt", NOW), profile("c", "Knapp", limit)),
        (("d", NOW + 365 * DAY), ("e", 5))))
    parsed = sync.parse_state(body, NOW)
    assert [p.modified for p in parsed.profiles] == [limit, NOW, limit]
    assert parsed.deleted == (("d", limit), ("e", 5))
    # Negative Zeiten gibt es nicht.
    weird = json.loads(body)
    weird["profiles"][0]["modified"] = -5
    weird["deleted"]["e"] = -1
    parsed = sync.parse_state(json.dumps(weird), NOW)
    assert parsed.profiles[0].modified == 0 and dict(parsed.deleted)["e"] == 0


def test_limits_on_what_a_peer_may_send():
    many = Library(tuple(profile(f"p{i}", f"Profil {i}", i + 1) for i in range(500)))
    assert len(sync.parse_state(sync.state_text(many), NOW).profiles) == 500
    too_many = replace(many, profiles=many.profiles + (profile("x", "zu viel", 1),))
    with pytest.raises(sync.SyncError) as error:
        sync.parse_state(sync.state_text(too_many), NOW)
    assert error.value.reason == "format"
    # Zusammengeführt bleiben es höchstens 500.
    assert len(sync.merge(many, Library((profile("x", "zu viel", 1),)), NOW).profiles) == 500

    long = sync.parse_state(sync.state_text(Library((
        PeqProfile(name="N" * 200, id="a", source="S" * 200, modified=1),
        PeqProfile(name="  viele \n  Leerzeichen  ", id="b", modified=1),
        PeqProfile(name="   ", id="c", modified=1),
        PeqProfile(name="doppelt", id="a", modified=9),
    ))), NOW)
    assert [(p.id, p.name) for p in long.profiles] == [("a", "N" * 80), ("b", "viele Leerzeichen"), ("c", "Profil")]
    assert long.profiles[0].source == "S" * 80
    # Werte außerhalb der Gerätegrenzen werden begrenzt, fehlende Bänder aufgefüllt.
    odd = json.loads(sync.state_text(Library((profile("a", "x", 1),))))
    odd["profiles"][0]["preamp"] = -40
    odd["profiles"][0]["bands"] = odd["profiles"][0]["bands"][:3]
    parsed = sync.parse_state(json.dumps(odd), NOW).profiles[0]
    assert parsed.preamp == -12.0 and len(parsed.bands) == 10


@pytest.mark.parametrize("body", [
    "", "kein json", "[]", "null", '{"format":"etwas-anderes","version":1,"profiles":[],"deleted":{}}',
    '{"format":"utws5-peq-sync","version":2,"profiles":[],"deleted":{}}',
    '{"format":"utws5-peq-sync","version":1,"profiles":{},"deleted":{}}',
    '{"format":"utws5-peq-sync","version":1,"profiles":[],"deleted":[]}',
    '{"format":"utws5-peq-sync","version":1,"profiles":[{"id":"a"}],"deleted":{}}',
    '{"format":"utws5-peq-sync","version":1,"profiles":[{"id":"a","name":5}],"deleted":{}}',
    '{"format":"utws5-peq-sync","version":1,"profiles":[],"deleted":{"a":"gestern"}}',
    '{"format":"utws5-peq-sync","version":1,"profiles":["x"],"deleted":{}}',
])
def test_garbage_is_rejected_as_a_whole(body):
    with pytest.raises(sync.SyncError) as error:
        sync.parse_state(body, NOW)
    assert error.value.reason == "format"


# ------------------------------------------------------------------------------ Loopback

class Wire:
    """Steht für DNS-SD: Jeder angemeldete Dienst sieht die anderen auf 127.0.0.1."""

    def __init__(self) -> None:
        self.nodes: dict[str, tuple] = {}
        # Schlüssel → TXT-Einträge, die dieser Knoten den anderen vorspiegelt (für den Fall „falscher Code“).
        self.forged: dict[str, dict[str, str]] = {}

    def discovery(self, key: str):
        wire = self

        class Discovery:
            def start(self, instance, port, txt, on_found, on_lost):
                shown = {**txt, **wire.forged.get(key, {})}
                for other_instance, other_port, other_txt, other_found, _lost in list(wire.nodes.values()):
                    other_found(instance, shown, "127.0.0.1", port)
                    on_found(other_instance, other_txt, "127.0.0.1", other_port)
                wire.nodes[key] = (instance, port, shown, on_found, on_lost)
                return True

            def stop(self):
                node = wire.nodes.pop(key, None)
                if node is not None:
                    for _instance, _port, _txt, _found, lost in list(wire.nodes.values()):
                        lost(node[0])

        return Discovery()


class Node:
    def __init__(self, wire: Wire, key: str, library: Library = Library()) -> None:
        self.store = profile_store(None)
        self.store.update(lambda _old: library)
        self.service = sync.SyncService(lambda: self.store.value, self.store.update, wire.discovery(key))
        self.service.CHANGE_DELAY_S = 0.1
        self.store.subscribe(self.service.library_changed)
        self.id = f"{key}-0000-0000"

    def start(self, code: str) -> None:
        assert self.service.start(code, self.id, f"Gerät {self.id[0].upper()}")

    def names(self) -> set[str]:
        return {p.name for p in self.store.value.profiles}


@pytest.fixture
def wire():
    wire = Wire()
    nodes: list[Node] = []
    wire.node = lambda key, library=Library(): nodes.append(Node(wire, key, library)) or nodes[-1]
    yield wire
    for node in nodes:
        node.service.stop()


def test_two_services_exchange_and_keep_each_other_up_to_date(wire):
    now = int(time.time() * 1000)
    a = wire.node("a", Library((profile("1", "Nur A", now - 5000),)))
    b = wire.node("b", Library((profile("2", "Nur B", now - 4000),)))
    a.start(CODE)
    b.start("K7PQ2XM4WD")
    until(lambda: a.names() == b.names() == {"Nur A", "Nur B"})
    until(lambda: all(peer.last_sync is not None and peer.problem is None for peer in a.service.peers + b.service.peers))
    assert [peer.name for peer in a.service.peers] == ["Gerät B"] and [peer.name for peer in b.service.peers] == ["Gerät A"]
    assert a.service.foreign == b.service.foreign == 0

    # Änderung auf A kommt von selbst bei B an …
    a.store.update(lambda lib: replace(lib, profiles=tuple(replace(p, name="Umbenannt").touched() if p.id == "2" else p for p in lib.profiles)))
    until(lambda: b.names() == {"Nur A", "Umbenannt"})
    # … und eine Löschung auf B bei A, samt Vermerk.
    stamp = int(time.time() * 1000)
    b.store.update(lambda lib: Library(tuple(p for p in lib.profiles if p.id != "2"), (("2", stamp),)))
    until(lambda: a.names() == {"Nur A"})
    assert a.store.value.deleted == b.store.value.deleted == (("2", stamp),)

    # Geht ein Gerät aus dem Netz, bleibt es in der Liste, aber als abwesend.
    b.service.stop()
    until(lambda: [peer.present for peer in a.service.peers] == [False])


def test_devices_with_another_code_are_counted_but_never_contacted(wire):
    now = int(time.time() * 1000)
    a = wire.node("a", Library((profile("1", "Nur A", now),)))
    c = wire.node("c", Library((profile("3", "Fremd", now),)))
    a.start(CODE)
    c.start("ABCDE-FGHJK")
    until(lambda: a.service.foreign == 1 and c.service.foreign == 1)
    time.sleep(1.5)
    assert a.service.peers == [] and c.service.peers == []
    assert a.names() == {"Nur A"} and c.names() == {"Fremd"}
    # Übernimmt das fremde Gerät den Code, gehört es dazu.
    c.service.stop()
    c.start(CODE)
    until(lambda: a.names() == c.names() == {"Nur A", "Fremd"})
    assert a.service.foreign == 0


def test_a_peer_that_only_claims_the_group_fails_the_mac_check(wire):
    """Das Gruppen-Kennzeichen ist öffentlich; ohne den Schlüssel dahinter gibt es keine Daten."""
    now = int(time.time() * 1000)
    a = wire.node("a", Library((profile("1", "Nur A", now),)))
    liar = wire.node("x", Library((profile("9", "Eingeschleust", now),)))
    wire.forged["x"] = {"g": TAG}
    a.start(CODE)
    liar.start("ABCDE-FGHJK")
    until(lambda: [peer.problem for peer in a.service.peers] == ["auth"])
    time.sleep(0.5)
    assert a.names() == {"Nur A"} and liar.names() == {"Eingeschleust"}
    assert a.service.peers[0].last_sync is None


def exchange(port: int, *lines: dict) -> list[dict]:
    answers = []
    with socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
        reader = sock.makefile("rb")
        for line in lines:
            sock.sendall(json.dumps(line).encode("utf-8") + b"\n")
            reply = reader.readline()
            if not reply:
                break
            answers.append(json.loads(reply))
    return answers


def test_the_server_answers_wrong_mac_and_wrong_version_with_an_error(wire):
    now = int(time.time() * 1000)
    a = wire.node("a", Library((profile("1", "Nur A", now),)))
    a.start(CODE)
    port = a.service.port
    hello = {"v": 1, "id": "angreifer", "name": "X", "nonce": NONCE_C}
    body = sync.state_text(Library((profile("9", "Eingeschleust", now + 1000),), (("1", now + 1000),)))

    hello_back, verdict = exchange(port, hello, {"mac": "00" * 32, "body": body})
    assert hello_back["v"] == 1 and hello_back["id"] == a.id and len(hello_back["nonce"]) == 32
    assert verdict == {"error": "auth"}
    # Auch ein MAC mit dem richtigen Schlüssel, aber für einen anderen Text oder die falsche Rolle, zählt nicht.
    key = sync.derive_key(CODE)
    for forged in (lambda nonce_s: sync.sign(key, "s", NONCE_C, nonce_s, body), lambda nonce_s: sync.sign(key, "c", NONCE_C, nonce_s, body + " ")):
        with socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
            reader = sock.makefile("rb")
            sock.sendall(json.dumps(hello).encode() + b"\n")
            nonce_s = json.loads(reader.readline())["nonce"]
            sock.sendall(json.dumps({"mac": forged(nonce_s), "body": body}).encode() + b"\n")
            assert json.loads(reader.readline()) == {"error": "auth"}
    assert exchange(port, {**hello, "v": 2}) == [{"error": "version"}]
    assert exchange(port, {"v": 1, "id": "x", "nonce": "kurz"}) == [{"error": "format"}]
    time.sleep(0.2)
    assert a.names() == {"Nur A"} and a.store.value.deleted == ()
    assert a.service.peers == []  # wer sich nicht ausweist, taucht nicht in der Geräteliste auf

    # Mit richtigem MAC kommt die zusammengeführte Bibliothek zurück, signiert in der Server-Rolle.
    with socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
        reader = sock.makefile("rb")
        sock.sendall(json.dumps(hello).encode() + b"\n")
        nonce_s = json.loads(reader.readline())["nonce"]
        mine = sync.state_text(Library((profile("7", "Vom Telefon", now),)))
        sock.sendall(json.dumps({"mac": sync.sign(key, "c", NONCE_C, nonce_s, mine), "body": mine}, ensure_ascii=False).encode() + b"\n")
        answer = json.loads(reader.readline())
    assert answer["mac"] == sync.sign(key, "s", NONCE_C, nonce_s, answer["body"])
    assert {p.name for p in sync.parse_state(answer["body"], now).profiles} == {"Nur A", "Vom Telefon"}
    until(lambda: a.names() == {"Nur A", "Vom Telefon"})


def test_two_app_models_sync_their_libraries(tmp_path):
    wire = Wire()
    a = AppModel(tmp_path / "a", tmp_path / "cache", discovery=wire.discovery("a"))
    b = AppModel(tmp_path / "b", tmp_path / "cache", discovery=wire.discovery("b"))
    try:
        a.create_profile("Nur A")
        b.create_profile("Nur B")
        a.set_sync_enabled(True)
        code = a.settings.sync_code
        assert sync.normalize_code(code) == code and a.settings.client_id
        b.set_sync_enabled(True)
        assert b.settings.sync_code != code  # jedes Gerät bekommt zunächst seinen eigenen Code
        assert b.set_sync_code("nicht gültig") is False
        assert b.set_sync_code(sync.format_code(code).lower()) is True
        until(lambda: {p.name for p in a.profiles} == {p.name for p in b.profiles} == {"Nur A", "Nur B"})

        target = next(p.id for p in a.profiles if p.name == "Nur B")
        a.rename_profile(target, "Umbenannt auf A")
        until(lambda: any(p.name == "Umbenannt auf A" for p in b.profiles))
        b.select_profile(target)
        b.update_band(0, PeqBand(gain=-3.0))
        until(lambda: a.library.find(target).bands[0].gain == -3.0)
        b.delete_profile(target)
        until(lambda: a.library.find(target) is None)
        until(lambda: a.library.deleted == b.library.deleted and len(a.library.deleted) == 1)

        a.set_sync_enabled(False)
        assert not a.sync.running
        b.create_profile("Nur noch B")
        time.sleep(2.0)
        assert all(p.name != "Nur noch B" for p in a.profiles)
    finally:
        a.shutdown()
        b.shutdown()
