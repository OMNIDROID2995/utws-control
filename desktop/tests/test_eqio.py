import pytest

from utws5 import eqio, peq
from utws5.eqio import ImportError_
from utws5.peq import FilterType, PeqBand, PeqProfile

# Unverändert aus der AutoEq-Datenbank: oratory1990 / Moondrop Blessing 2.
AUTOEQ = """Preamp: -3.3 dB
Filter 1: ON LSC Fc 105 Hz Gain 3.3 dB Q 0.70
Filter 2: ON PK Fc 1788 Hz Gain -3.0 dB Q 0.66
Filter 3: ON PK Fc 820 Hz Gain 2.2 dB Q 1.20
Filter 4: ON PK Fc 183 Hz Gain -1.4 dB Q 0.98
Filter 5: ON PK Fc 4409 Hz Gain 2.4 dB Q 0.47
Filter 6: ON HSC Fc 10000 Hz Gain -4.5 dB Q 0.70
Filter 7: ON PK Fc 4129 Hz Gain 0.9 dB Q 3.28
Filter 8: ON PK Fc 2785 Hz Gain -0.8 dB Q 3.98
Filter 9: ON PK Fc 1939 Hz Gain 0.5 dB Q 3.63
Filter 10: ON PK Fc 1358 Hz Gain -0.4 dB Q 4.13
"""


def test_reads_an_autoeq_parametric_file():
    result = eqio.parse(AUTOEQ, "Blessing 2")
    (profile,) = result.profiles
    assert result.notes == ()
    assert profile.name == "Blessing 2"
    assert profile.preamp == -3.3
    assert len(profile.bands) == 10
    assert profile.bands[0] == PeqBand(FilterType.LOW_SHELF, 105, 3.3, 0.7)
    assert profile.bands[5] == PeqBand(FilterType.HIGH_SHELF, 10000, -4.5, 0.7)
    assert profile.bands[9] == PeqBand(FilterType.PEAK, 1358, -0.4, 4.13)


def test_exported_text_reads_back_identically():
    (original,) = eqio.parse(AUTOEQ, "x").profiles
    (again,) = eqio.parse(eqio.to_parametric_text(original), "x").profiles
    assert again.bands == original.bands and again.preamp == original.preamp


def test_json_export_keeps_names_and_gets_fresh_ids():
    profiles = [PeqProfile(name="A", preamp=-2.0), PeqProfile(name="B")]
    back = eqio.parse(eqio.to_json(profiles), "ignored").profiles
    assert [p.name for p in back] == ["A", "B"]
    assert back[0].preamp == -2.0
    assert back[0].id != profiles[0].id


def test_reads_a_profile_file_written_by_the_android_app():
    # So schreibt kotlinx.serialization die Datei (encodeDefaults, prettyPrint).
    text = """{
        "format": "utws5-peq", "version": 1,
        "profiles": [{
            "id": "0b0e9c1e-5a1f-4c6e-9a53-1f3a8f0c2d11", "name": "Vom Telefon", "preamp": -3.3,
            "bands": [{"type": "LOW_SHELF", "freq": 105, "gain": 3.3, "q": 0.7}, {"type": "HIGH_SHELF", "freq": 10000, "gain": -4.5, "q": 0.7}],
            "source": null
        }]
    }"""
    (profile,) = eqio.parse(text, "x").profiles
    assert profile.name == "Vom Telefon" and profile.preamp == -3.3 and profile.source is None
    assert profile.bands[0] == PeqBand(FilterType.LOW_SHELF, 105, 3.3, 0.7)
    assert profile.bands[1].type == FilterType.HIGH_SHELF
    assert len(profile.bands) == 10  # aufgefüllt
    # Und der eigene Export nutzt dieselben Schlüssel und Typnamen.
    exported = eqio.to_json([profile])
    assert '"format": "utws5-peq"' in exported and '"type": "LOW_SHELF"' in exported and '"freq": 105,' in exported


def test_handles_rew_spacing_disabled_unsupported_and_surplus_filters():
    lines = [
        "Filter  1: ON  PK       Fc   1,788 Hz  Gain  -3.0 dB  Q  0.660",
        "Filter  2: OFF PK       Fc     555 Hz  Gain   9.0 dB  Q  1.000",
        "Filter  3: ON  HP       Fc      20 Hz",
        "Filter  4: ON  LS       Fc     100 Hz  Gain  20.0 dB",
    ]
    lines += ["Filter %d: ON PK Fc %d Hz Gain %.1f dB Q 1.00" % (5 + i, 200 + i * 100, 0.1 * (i + 1)) for i in range(10)]
    result = eqio.parse("\n".join(lines), "x")
    bands = result.profiles[0].bands
    assert len(bands) == 10
    assert bands[0] == PeqBand(FilterType.PEAK, 1788, -3.0, 0.66)
    # Shelf ohne Q bekommt 0,71; +20 dB wird auf das Gerätemaximum begrenzt.
    assert bands[1] == PeqBand(FilterType.LOW_SHELF, 100, 12.0, 0.71)
    assert all(b.freq != 555 for b in bands)
    assert eqio.UnsupportedFilters(("HP",)) in result.notes
    assert eqio.TooManyFilters(total=12, dropped=2) in result.notes
    assert eqio.Clamped(1) in result.notes
    # Weggefallen sind die beiden schwächsten (0,1 und 0,2 dB).
    assert all(b.gain not in (0.1, 0.2) for b in bands)


def test_fits_a_graphic_eq_curve():
    # Kurve aus einem bekannten Profil erzeugen und prüfen, dass die Annäherung sie trifft.
    reference = [PeqBand(FilterType.PEAK, 125, 4.0, 1.41), PeqBand(FilterType.PEAK, 4000, -5.0, 1.41)]
    line = "GraphicEQ: " + "; ".join("%.0f %.1f" % (hz, peq.gain_at(reference, hz) - 6.0) for hz in peq.log_frequencies(127))
    result = eqio.parse(line, "Wavelet")
    (profile,) = result.profiles
    (note,) = result.notes
    assert isinstance(note, eqio.FittedFromGraphicEq) and note.max_error_db < 1.0
    for hz in (125.0, 1000.0, 4000.0):
        wanted = peq.gain_at(reference, hz) - 6.0
        assert abs(wanted - (profile.preamp + peq.gain_at(profile.bands, hz))) < 1.0


def test_rejects_text_without_filters():
    for text, reason in (("Hallo Welt", "NO_FILTERS"), ("  ", "EMPTY"), ('{"foo": 1}', "BAD_JSON"), ("[1, 2]", "BAD_JSON")):
        with pytest.raises(ImportError_) as error:
            eqio.parse(text, "x")
        assert error.value.reason.name == reason


def test_biquad_response_hits_the_band_gain_at_its_centre():
    peak = PeqBand(FilterType.PEAK, 1000, 6.0, 1.41)
    assert peq.band_gain_at(peak, 1000.0) == pytest.approx(6.0, abs=0.01)
    assert peq.band_gain_at(peak, 20.0) == pytest.approx(0.0, abs=0.1)
    shelf = PeqBand(FilterType.LOW_SHELF, 200, -4.0, 0.71)
    assert peq.band_gain_at(shelf, 20.0) == pytest.approx(-4.0, abs=0.1)
    assert peq.band_gain_at(shelf, 10000.0) == pytest.approx(0.0, abs=0.05)


def test_normalising_rounds_half_up_and_clamps():
    band = PeqBand(FilterType.PEAK, 5, 0.25, 0.125).normalized()
    assert band == PeqBand(FilterType.PEAK, 20, 0.3, 0.25)
    assert PeqBand(gain=-99.0, q=99.0, freq=99999).normalized() == PeqBand(FilterType.PEAK, 20000, -12.0, 8.0)


def test_file_names():
    assert eqio.file_name('A/B: "C"', "txt") == "A_B_ _C_.txt"
    assert eqio.clean_import_name("Moondrop Blessing 2 ParametricEQ.txt", "x") == "Moondrop Blessing 2"
    assert eqio.clean_import_name(".txt", "Importiert") == "Importiert"
