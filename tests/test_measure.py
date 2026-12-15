from __future__ import annotations

import math

import pytest

from infiniium import Infiniium
from infiniium.testing import RecordingTransport


@pytest.fixture
def acquired(scope: Infiniium) -> Infiniium:
    scope.timebase.setup(scale=20e-6, reference="LEFT", position=0)
    scope.ch1.setup(scale=1.0, offset=2.5)
    scope.ch2.setup(scale=0.5, offset=1.5)
    scope.digitize()
    return scope


def test_query_strings(acquired: Infiniium, rec: RecordingTransport) -> None:
    rec.reset()
    acquired.measure.vmax(1)
    acquired.measure.vavg("CHAN2", "cycle")
    acquired.measure.vrms(3, coupling="AC")
    acquired.measure.area(2)
    acquired.measure.value_at(1e-6, 1)
    acquired.measure.delta_time(1, 2)
    assert rec.queries == [
        ":MEASure:VMAX? CHAN1",
        ":MEASure:VAVerage? CYCL,CHAN2",
        ":MEASure:VRMS? DISP,AC,CHAN3",
        ":MEASure:AREA? DISP,CHAN2",
        ":MEASure:VTIMe? 1E-06,CHAN1",
        ":MEASure:DELTatime? CHAN1,CHAN2",
    ]


def test_values(acquired: Infiniium) -> None:
    m = acquired.measure
    assert m.vmax(1) == pytest.approx(5.0, abs=0.02)
    assert m.vmin(1) == pytest.approx(0.0, abs=0.02)
    assert m.rise_time(1) == pytest.approx(20e-6 * math.log(9), rel=0.05)  # 10-90 % of RC
    assert m.vmax(2) == pytest.approx(10e-6 * 5 / 20e-6 + 0.1, rel=0.02)  # peak inrush
    assert m.value_at(20e-6, 1) == pytest.approx(5 * (1 - math.exp(-1)), abs=0.02)


def test_frequency(scope: Infiniium) -> None:
    scope.timebase.scale = 1e-6
    scope.digitize()
    assert scope.measure.frequency(3) == pytest.approx(1e6, rel=0.01)
    assert scope.measure.period(3) == pytest.approx(1e-6, rel=0.01)


def test_invalid_is_nan(acquired: Infiniium) -> None:
    # A 1 MHz frequency cannot be measured on a single RC edge.
    assert math.isnan(acquired.measure.frequency(1))


def test_send_valid_suffix_is_ignored(acquired: Infiniium) -> None:
    acquired.measure.send_valid = True
    assert acquired.measure.vmax(1) == pytest.approx(5.0, abs=0.02)


def test_results_with_statistics(acquired: Infiniium) -> None:
    acquired.measure.statistics = "ON"
    acquired.measure.add("VMAX", 1)
    acquired.measure.add("VMIN", 1)
    res = acquired.measure.results()
    assert [r["name"] for r in res] == ["V min(1)", "V max(1)"]
    assert set(res[0]) == {"name", "current", "min", "max", "mean", "std_dev", "count"}


def test_results_without_statistics(acquired: Infiniium) -> None:
    acquired.measure.statistics = "CURRent"
    acquired.measure.add("VPP", 1)
    res = acquired.measure.results()
    assert len(res) == 1 and res[0]["name"] is None
    assert res[0]["current"] == pytest.approx(acquired.measure.vpp(1))


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        ("VMAX(1),5.0", [{"name": "VMAX(1)", "current": 5.0}]),
        ("VMAX(1),5.0,0", [{"name": "VMAX(1)", "current": 5.0, "state": 0.0}]),
        ("Freq(1),9.99999E+37,4", [{"name": "Freq(1)", "current": math.nan, "state": 4.0}]),
        (
            "A,1,0.9,1.1,1.0,0.05,10,B,2,0,1.5,2.5,2,0.1,20",
            [
                {"name": "A", "current": 1.0, "min": 0.9, "max": 1.1, "mean": 1.0, "std_dev": 0.05, "count": 10.0},
                {
                    "name": "B",
                    "current": 2.0,
                    "state": 0.0,
                    "min": 1.5,
                    "max": 2.5,
                    "mean": 2.0,
                    "std_dev": 0.1,
                    "count": 20.0,
                },
            ],
        ),
        ("", []),
        # captured from an MSOS804A
        (
            "V p-p(1),1.1202E-01,1.1202E-01,1.1202E-01,1.1202E-01,0.0E+00,1.00000E+00",
            [
                {
                    "name": "V p-p(1)",
                    "current": 0.11202,
                    "min": 0.11202,
                    "max": 0.11202,
                    "mean": 0.11202,
                    "std_dev": 0.0,
                    "count": 1.0,
                },
            ],
        ),
        ("1.1202E-01", [{"name": None, "current": 0.11202}]),
        ("1.0,9.99999E+37", [{"name": None, "current": 1.0}, {"name": None, "current": math.nan}]),
    ],
)
def test_results_parsing(
    scope: Infiniium, monkeypatch: pytest.MonkeyPatch, answer: str, expected: list[dict[str, object]]
) -> None:
    monkeypatch.setattr(scope, "query", lambda cmd, validate=None: answer)
    got = scope.measure.results()
    assert len(got) == len(expected)
    for g, e in zip(got, expected, strict=True):
        assert g.keys() == e.keys()
        for k, v in e.items():
            if isinstance(v, float) and math.isnan(v):
                assert math.isnan(g[k])
            else:
                assert g[k] == v
