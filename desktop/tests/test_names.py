"""Lange Preset-Namen (NameExt2) gegen die verbindlichen Testvektoren."""
import json
from pathlib import Path

import pytest

from utws5 import gaia, names

HERE = Path(__file__).resolve().parent
VECTORS = json.loads((HERE / "data" / "nameext2_testvectors.json").read_text(encoding="utf-8"))
# Das Original liegt im privaten Ordner (nicht im Repository, im Paketbau nicht dabei).
ORIGINAL = HERE.parent.parent / "privat" / "nameext2_testvectors.json"


def test_the_copy_of_the_vectors_is_the_original():
    if not ORIGINAL.is_file():
        pytest.skip("privater Ordner nicht vorhanden")
    assert json.loads(ORIGINAL.read_text(encoding="utf-8")) == VECTORS
    assert len(VECTORS) == 7


def test_the_dictionary_is_the_original():
    original = HERE.parent.parent / "privat" / "nameext2_dict.json"
    if not original.is_file():
        pytest.skip("privater Ordner nicht vorhanden")
    shipped = HERE.parent / "src" / "utws5" / "data" / "nameext2_dict.json"
    assert json.loads(shipped.read_text(encoding="utf-8")) == json.loads(original.read_text(encoding="utf-8"))


@pytest.mark.parametrize("vector", VECTORS, ids=[v["text"][:24] for v in VECTORS])
def test_vector(vector):
    stream = bytes.fromhex(vector["stream_hex"])
    assert names.fit(vector["text"]) == (stream, vector["stored"])
    assert names.stored_text(vector["text"], extended=True) == vector["stored"]
    assert names.decode(stream) == vector["stored"]
    assert names.encode(vector["stored"]) == stream
    assert len(stream) <= names.CAPACITY

    field = names.name_field(stream)
    assert field.hex() == vector["name_field_hex"]
    assert len(field) == gaia.PRESET_NAME_BYTES and field[0] == names.MARK

    bands = vector["bands_gain_freq_q100_filter"]
    assert names.needs_bands(stream) == (bands is not None)
    if bands is None:
        assert len(stream) < names.HEAD
        return
    body = stream[names.HEAD:]
    packed = names.pack(body)
    assert packed == [tuple(band) for band in bands]
    assert names.unpack(packed) == body
    # Die Bandwerte sind gültige EQ-Werte ohne Anhebung – der Slot würde beim Aktivieren nichts lauter machen.
    for gain, freq, q, kind in packed:
        assert -120 <= gain <= 0 and 20 <= freq <= 20000 and 25 <= q <= 800 and kind in (0, 1, 2)
    # Aus Namensfeld und Bändern entsteht wieder der gespeicherte Text.
    assert names.decode(field[1:] + names.unpack(packed)) == vector["stored"]


def test_pack_and_unpack_are_inverse_for_arbitrary_bytes():
    for body in (b"", b"\x01", bytes(range(1, 20)), b"\xff" * 19, b"\x80\x00"[:1] + b"\x7f" * 18):
        assert names.unpack(names.pack(body)) == body
    assert names.pack(b"") == [names.EMPTY_BAND] * 5


def test_unpack_rejects_values_that_cannot_come_from_a_name():
    good = names.pack(bytes(range(1, 20)))
    assert names.unpack(good) is not None
    for bad in ((10, 100, 100, 0), (0, 19, 100, 0), (0, 100, 24, 0), (0, 100, 100, 3), (-121, 100, 100, 0), (0, 100, 600, 0)):
        assert names.unpack([bad] + good[1:]) is None


def test_plain_names_stay_plain():
    assert names.is_plain("Hexa") and names.is_plain("12345678")
    assert not names.is_plain("123456789") and not names.is_plain("") and not names.is_plain("\x7fabc")
    assert not names.is_plain("Bässe +3")  # neun Byte in UTF-8
    assert names.stored_text("Hexa", extended=True) == "Hexa" == names.stored_text("Hexa", extended=False)
    assert names.stored_text("  Mein \0 Name ", extended=False) == "Mein Nam"
    assert names.stored_text("", extended=True) == ""
    # Ohne Namensspeicher wird auf acht Byte gekürzt, ohne ein Zeichen zu zerschneiden.
    assert names.cut_plain("Bässe für alle") == "Bässe f"
    assert names.cut_plain("ääääää") == "ääää"
    assert len(names.cut_plain("日本語のなまえ").encode("utf-8")) <= 8


def test_long_names_are_cut_from_the_end():
    stream, stored = names.fit("Mein eigenes Preset 2027 - Bässe +3 für lange Fahrten")
    assert stored == "Mein eigenes Preset 2027" and len(stream) <= names.CAPACITY
    assert names.decode(stream) == stored


class Memory:
    """Der Verstärker aus Sicht des Namens-Codecs."""

    def __init__(self, store_name: bytes = b"UserEq3") -> None:
        self.names = [b"UserEq1", b"UserEq2", store_name]
        self.bands = [[(0, 1000, 141, 0)] * 10 for _ in range(3)]
        self.fail_writes = False

    def read_name(self, slot):
        return self.names[slot]

    def read_band(self, slot, band):
        return self.bands[slot][band]

    def write_name(self, slot, field):
        if self.fail_writes:
            return False
        self.names[slot] = bytes(field).split(b"\0")[0]
        return True

    def write_band(self, slot, band, values):
        if self.fail_writes:
            return False
        self.bands[slot][band] = tuple(values)
        return True


LONG = "Audio-Technica ATH-ADX5000 (Yaxi A2000Z,AD2000X earpads) - GRAS 43AG-7 over-ear"


def test_initialize_turns_user_eq_3_into_the_name_store_and_nothing_else():
    io = Memory()
    assert names.scheme(io) == 0
    assert names.initialize(io) is True
    assert names.scheme(io) == 2 and io.names == [b"UserEq1", b"UserEq2", b"NameExt2"]
    assert io.bands[2] == [names.EMPTY_BAND] * 10
    assert io.bands[0] == io.bands[1] == [(0, 1000, 141, 0)] * 10
    assert names.initialize(io) is True  # ein zweites Mal ändert nichts


def test_write_and_read_per_slot():
    io = Memory()
    names.initialize(io)
    assert names.write(io, 0, LONG, 2) == names.SlotName(LONG, "long")
    assert names.write(io, 1, "Soranik ION-4 (Vietnamese domestic market edition) - 711 in-ear", 2).kind == "long"
    # Slot 0 liegt in den Bändern 0–4, Slot 1 in 5–9 des Namensspeichers.
    assert io.bands[2][:5] == [(-41, 2019, 142, 1), (-86, 12569, 64, 1), (-77, 3781, 183, 1), (0, 15892, 25, 0), (0, 20, 25, 0)]
    assert io.bands[2][5:] == [(-76, 441, 153, 1), (0, 4644, 25, 0), (0, 20, 25, 0), (0, 20, 25, 0), (0, 20, 25, 0)]
    assert names.read(io, 0, 2).text == LONG
    assert names.read(io, 1, 2).text.startswith("Soranik ION-4")
    # Die Kurven der Slots selbst bleiben unberührt.
    assert io.bands[0] == io.bands[1] == [(0, 1000, 141, 0)] * 10

    # Kurzer Langname (unter sieben Byte Strom) braucht keine Bänder.
    before = list(io.bands[2])
    assert names.write(io, 0, "Truthear Hexa - 711 in-ear", 2).kind == "long"
    assert io.names[0] == bytes.fromhex("7f0c5284") and io.bands[2] == before
    assert names.read(io, 0, 2).text == "Truthear Hexa - 711 in-ear"

    assert names.write(io, 0, "Hexa", 2) == names.SlotName("Hexa", "plain")
    assert io.names[0] == b"Hexa"


def test_without_the_store_only_the_field_is_written():
    io = Memory()
    assert names.write(io, 1, "Truthear Hexa", 0) == names.SlotName("Truthear", "plain")
    assert io.names == [b"UserEq1", b"Truthear", b"UserEq3"] and io.bands[2] == [(0, 1000, 141, 0)] * 10
    # Der Namensspeicher selbst und unsinnige Eingaben werden nie beschrieben.
    assert names.write(io, 2, "Böse", 0) is None and names.write(io, 0, "  ", 0) is None
    assert io.names[2] == b"UserEq3"


def test_damaged_long_names_are_marked_unreadable():
    io = Memory()
    names.initialize(io)
    names.write(io, 0, LONG, 2)
    io.bands[2][1] = (5, 100, 100, 0)  # jemand hat in der Original-App an UserEq3 gedreht
    damaged = names.read(io, 0, 2)
    assert damaged.kind == "unreadable"
    # Ein Name, der nur wie ein Langname aussieht, wird ohne Namensspeicher als Klartext gezeigt.
    assert names.read(io, 0, 0).kind == "plain"


def test_failed_writes_are_reported():
    io = Memory()
    names.initialize(io)
    io.fail_writes = True
    assert names.write(io, 0, LONG, 2) is None
    assert names.initialize(Memory()) is True
    broken = Memory()
    broken.fail_writes = True
    assert names.initialize(broken) is False


def test_old_name_ext_1_names_are_migrated():
    io = Memory(store_name=names.MAGIC_OLD)
    text = "Truthear Hexa lang"
    raw = text.encode("utf-8")
    head, rest = raw[:8], raw[8:]
    payload = bytes((names._crc8(head),)) + rest.ljust(14, b"\0")
    io.names[0] = head
    for i in range(5):
        v = int.from_bytes(payload[i * 3:i * 3 + 3], "big")
        io.bands[2][i] = (0, 20 + (v >> 10), 25 + ((v >> 1) & 0x1FF), v & 1)
    assert names.scheme(io) == 1
    assert names.read(io, 0, 1) == names.SlotName(text, "long")
    assert names.initialize(io) is True
    assert names.scheme(io) == 2 and names.read(io, 0, 2) == names.SlotName(text, "long")
