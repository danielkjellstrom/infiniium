from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from infiniium import Infiniium, Preamble, ProtocolError, ValidationError, Waveform
from infiniium.testing import RecordingTransport
from infiniium.waveform import raw_to_values

# Shape of a real :WAVeform:PREamble? answer (header off), 24 fields.
REAL_PREAMBLE = (
    "2,1,1000000,1,5.00000E-11,-2.50000E-05,0,1.33333E-05,2.50000E+00,0,1,5.00000E-05,-2.50000E-05,"
    '8.00000E+00,2.50000E+00,"15 DEC 2026","10:46:00:00","MSOS804A:MY12345678",0,100,2,1,8.00000E+09,0.00000E+00'
)


class TestPreamble:
    def test_parse_real_shape(self) -> None:
        p = Preamble.parse(REAL_PREAMBLE)
        assert p.format == "WORD"
        assert p.type == "RAW"
        assert p.points == 1_000_000
        assert p.x_increment == 5e-11
        assert p.x_origin == -25e-6
        assert p.y_increment == pytest.approx(1.33333e-5)
        assert p.y_origin == 2.5
        assert p.coupling == "DC"
        assert p.date == "15 DEC 2026"
        assert p.frame_model == "MSOS804A:MY12345678"
        assert p.acquire_mode == "RTIME"
        assert (p.x_units, p.y_units) == ("s", "V")
        assert p.max_bandwidth == 8e9
        assert p.segment_count is None

    def test_segment_count(self) -> None:
        assert Preamble.parse(REAL_PREAMBLE + ",50").segment_count == 50

    def test_unknown_codes_kept(self) -> None:
        p = Preamble.parse(REAL_PREAMBLE.replace("2,1,", "9,77,", 1))
        assert (p.format, p.type) == ("9", "77")

    def test_too_short(self) -> None:
        with pytest.raises(ProtocolError):
            Preamble.parse("2,1,100")


def test_raw_to_values_and_holes() -> None:
    p = Preamble.parse(REAL_PREAMBLE)
    raw = np.array([0, 1000, -1000, -32768], dtype="<i2")
    v = raw_to_values(raw, p)
    assert v[0] == 2.5
    assert v[1] == pytest.approx(2.5 + 1000 * 1.33333e-5)
    assert np.isnan(v[3])


class TestFetch:
    def test_word_fetch_commands(self, scope: Infiniium, rec: RecordingTransport) -> None:
        scope.digitize()
        rec.reset()
        scope.waveform.fetch(1)
        assert rec.writes == [
            ":WAVeform:SOURce CHAN1",
            ":WAVeform:VIEW ALL",
            ":WAVeform:STReaming 0",
            ":WAVeform:FORMat WORD",
            ":WAVeform:BYTeorder LSBFIRST",
        ]
        assert rec.queries == [":WAVeform:PREamble?", ":WAVeform:DATA?"]

    def test_values(self, scope: Infiniium) -> None:
        scope.ch1.setup(scale=1.0, offset=2.5)
        scope.timebase.setup(scale=20e-6, reference="LEFT", position=0)
        wf = scope.capture(1)
        assert isinstance(wf, Waveform)
        assert wf.units == "V"
        assert wf.t[0] == pytest.approx(0.0)
        assert wf.duration == pytest.approx(200e-6, rel=1e-3)
        assert wf.y[-1] == pytest.approx(5.0, abs=0.02)  # 10 tau later
        assert wf.y[0] == pytest.approx(0.0, abs=0.02)
        assert wf.raw is not None and wf.raw.dtype == np.dtype("<i2")

    def test_chunked_equals_single(self, scope: Infiniium, rec: RecordingTransport) -> None:
        scope.digitize()
        whole = scope.waveform.fetch(3, chunk_points=None)
        rec.reset()
        chunked = scope.waveform.fetch(3, chunk_points=3000)
        assert np.array_equal(whole.y, chunked.y)
        assert np.array_equal(whole.t, chunked.t)
        data_q = [q for q in rec.queries if q.startswith(":WAVeform:DATA?")]
        assert data_q == [
            ":WAVeform:DATA? 1,3000",
            ":WAVeform:DATA? 3001,3000",
            ":WAVeform:DATA? 6001,3000",
            ":WAVeform:DATA? 9001,1000",
        ]

    def test_start_size(self, scope: Infiniium) -> None:
        scope.digitize()
        whole = scope.waveform.fetch(1)
        part = scope.waveform.fetch(1, start=101, size=50)
        assert np.array_equal(part.y, whole.y[100:150])
        assert np.array_equal(part.t, whole.t[100:150])

    def test_start_size_out_of_range(self, scope: Infiniium) -> None:
        scope.digitize()
        with pytest.raises(ValidationError):
            scope.waveform.fetch(1, start=0)
        with pytest.raises(ValidationError):
            scope.waveform.fetch(1, start=9990, size=100)

    def test_byte_close_to_word(self, scope: Infiniium) -> None:
        scope.digitize()
        w = scope.waveform.fetch(3, fmt="WORD")
        b = scope.waveform.fetch(3, fmt="BYTE")
        assert np.nanmax(np.abs(w.y - b.y)) < 0.01

    def test_ascii(self, scope: Infiniium) -> None:
        scope.digitize()
        w = scope.waveform.fetch(3, fmt="WORD")
        a = scope.waveform.fetch(3, fmt="ascii")
        assert a.raw is None
        assert np.nanmax(np.abs(w.y - a.y)) < 1e-3

    def test_function_definition(self, scope: Infiniium) -> None:
        scope.function(1).multiply(1, 2)
        assert scope.function(1).definition == "MULT CHAN1,CHAN2"
        assert scope.system.header is False

    def test_function_source(self, scope: Infiniium) -> None:
        scope.function(1).multiply(1, 2)
        p = scope.capture("FUNC1")
        assert isinstance(p, Waveform) and p.source == "FUNC1"

    def test_digital_pod(self, scope: Infiniium) -> None:
        scope.enable_digital()
        scope.digitize()
        t, bits = scope.waveform.fetch_digital(1)
        assert bits.dtype == np.uint16 and t.size == bits.size
        assert bits[0] == 0 and bits[16] == 1

    def test_preamble_and_source_queries(self, scope: Infiniium) -> None:
        scope.digitize()
        scope.waveform.select("CHANNEL2")
        assert scope.waveform.source == "CHAN2"
        assert scope.waveform.points == 10000
        assert scope.waveform.type == "RAW"
        assert scope.waveform.preamble().y_units == "A"


class TestWaveformObject:
    def _wf(self) -> Waveform:
        p = Preamble.parse(REAL_PREAMBLE)
        t = np.arange(1001) * 1e-6
        return Waveform("CHAN2", t, np.full(1001, 0.5), p)

    def test_integral_constant(self) -> None:
        p = Preamble.parse(REAL_PREAMBLE.replace("5.00000E-11", "1.00000E-06", 1))
        wf = Waveform("CHAN2", np.arange(1001) * 1e-6, np.full(1001, 0.5), p)
        assert wf.integral() == pytest.approx(0.5 * 1e-3)
        assert wf.cumulative_integral()[-1] == pytest.approx(0.5 * 1e-3)

    def test_inrush_charge_matches_physics(self, scope: Infiniium) -> None:
        """Simulated hot-plug: Q = C*V + I_load*t (10 uF * 5 V + 0.1 A * 200 us)."""
        scope.timebase.setup(scale=20e-6, reference="LEFT", position=0)
        scope.ch2.scale = 0.5
        scope.ch2.offset = 1.5
        wf = scope.capture(2)
        assert isinstance(wf, Waveform)
        expected = 10e-6 * 5.0 * (1 - np.exp(-10)) + 0.1 * 200e-6
        assert wf.integral() == pytest.approx(expected, rel=0.02)

    def test_window(self) -> None:
        w = self._wf().window(100e-6, 200e-6)
        assert w.t[0] == pytest.approx(100e-6, abs=1.5e-6) and w.t[-1] == pytest.approx(200e-6, abs=1.5e-6)
        assert len(w) in (100, 101)

    def test_csv_and_npz(self, tmp_path: Path) -> None:
        wf = self._wf()
        csv_path = wf.to_csv(tmp_path / "w.csv")
        assert csv_path.read_text().splitlines()[0] == "time_s,CHAN2_V"
        npz = wf.save_npz(tmp_path / "w.npz")
        back = Waveform.load_npz(npz)
        assert np.array_equal(back.y, wf.y) and back.preamble == wf.preamble and back.source == "CHAN2"
