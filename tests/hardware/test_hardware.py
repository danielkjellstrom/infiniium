"""Hardware tests. Each test restores the scope setup afterwards.

pytest -m hardware --resource TCPIP0::192.168.1.50::hislip0::INSTR
"""

from __future__ import annotations

import math
from collections.abc import Iterator

import numpy as np
import pytest

from infiniium import Infiniium, Waveform

pytestmark = pytest.mark.hardware


@pytest.fixture
def scope(hw_scope: Infiniium) -> Iterator[Infiniium]:
    hw_scope.read_errors()
    with hw_scope.preserved_setup():
        yield hw_scope
    assert hw_scope.read_errors() == [], "test left errors in the queue"


def test_identity(hw_scope: Infiniium) -> None:
    assert hw_scope.idn.manufacturer.upper().startswith(("KEYSIGHT", "AGILENT"))
    assert hw_scope.info.is_s_series, hw_scope.idn
    print(hw_scope.idn, hw_scope.transport)


def test_headers_off(hw_scope: Infiniium) -> None:
    assert hw_scope.system.header is False
    assert hw_scope.query("*OPC?") == "1"


@pytest.mark.parametrize("n", [1, 2, 3, 4])
def test_channel_settings_roundtrip(scope: Infiniium, n: int) -> None:
    ch = scope.channel(n)
    ch.display = True
    ch.input = "DC"
    ch.scale = 0.2
    assert ch.scale == pytest.approx(0.2, rel=1e-3)
    ch.offset = 0.1
    assert ch.offset == pytest.approx(0.1, abs=1e-3)
    ch.label = f"T{n}"
    assert ch.label == f"T{n}"
    ch.bandwidth_limit = 20e6
    assert ch.bandwidth_limit == pytest.approx(20e6)
    ch.bandwidth_limit = False
    assert isinstance(ch.probe_id, str)


def test_timebase_and_trigger(scope: Infiniium) -> None:
    scope.timebase.setup(scale=1e-6, position=2e-6, reference="LEFT")
    assert scope.timebase.scale == pytest.approx(1e-6)
    assert scope.timebase.reference == "LEFT"
    scope.timebase.reference_percent = 10
    assert scope.timebase.reference_percent == 10
    scope.trigger.edge(1, level=0.05, slope="NEG", sweep="AUTO")
    assert scope.trigger.mode == "EDGE"
    assert scope.trigger.edge_slope == "NEGATIVE"
    assert scope.trigger.level(1) == pytest.approx(0.05, abs=0.01)


def test_acquire(scope: Infiniium) -> None:
    scope.acquire.sample_rate = 10e9
    assert scope.acquire.sample_rate == pytest.approx(10e9)
    scope.acquire.points = 100_000
    assert scope.acquire.points == pytest.approx(100_000, rel=0.1)


@pytest.mark.parametrize("fmt", ["WORD", "BYTE", "ASCII"])
def test_capture_formats(scope: Infiniium, fmt: str) -> None:
    scope.ch1.setup(scale=0.05, offset=0, input="DC")
    scope.timebase.setup(scale=1e-6, reference="CENTer")
    scope.acquire.setup(sample_rate=10e9, points=10_000)
    scope.trigger.edge(1, level=0.0, sweep="AUTO")
    wf = scope.capture(1, fmt=fmt, timeout=10, force_trigger_after=1.0)
    assert isinstance(wf, Waveform)
    assert len(wf) >= 1000
    assert wf.preamble.x_increment == pytest.approx(1 / 10e9, rel=0.01)
    assert np.isfinite(wf.y).mean() > 0.9
    assert abs(float(np.nanmean(wf.y))) < 0.2  # open input reads ~0 V


def test_chunked_transfer_matches(scope: Infiniium) -> None:
    scope.acquire.setup(sample_rate=10e9, points=1_000_000)
    scope.trigger.sweep = "AUTO"
    scope.single()
    scope.wait_for_acquisition(timeout=10)
    a = scope.waveform.fetch(1, chunk_points=None)
    b = scope.waveform.fetch(1, chunk_points=250_000)
    assert np.array_equal(a.raw, b.raw)


def test_measurements(scope: Infiniium) -> None:
    scope.trigger.sweep = "AUTO"
    scope.digitize(1)
    v = scope.measure.vavg(1)
    assert math.isnan(v) or abs(v) < 0.5
    scope.measure.statistics = "ON"
    scope.measure.add("VPP", 1)
    names = [str(r["name"]).upper().replace(" ", "").replace("-", "") for r in scope.measure.results()]
    assert any("VPP" in n for n in names), names
    scope.measure.clear()


def test_math_function(scope: Infiniium) -> None:
    scope.function(1).multiply(1, 2)
    scope.function(1).display = True
    assert scope.function(1).definition.upper().startswith("MULT")
    assert scope.system.header is False


def test_markers(scope: Infiniium) -> None:
    scope.ch1.display = True
    scope.trigger.sweep = "AUTO"
    scope.digitize(1)
    m = scope.marker(1).track(1, 0.0, "T")
    assert scope.marker(1).type == "TRACK"
    assert m.x == pytest.approx(0.0, abs=1e-6)
    scope.marker(2).horizontal_line(1, 0.05, "H")
    assert scope.marker(2).y == pytest.approx(0.05, abs=0.01)
    scope.markers_off(2)


def test_digital_channels(scope: Infiniium) -> None:
    if scope.info.digital_channels == 0:
        pytest.skip("DSO model")
    scope.enable_digital()
    scope.digital(0).threshold = "CMOS33"
    assert scope.digital(0).threshold in ("CMOS33", pytest.approx(1.65, abs=0.1))
    scope.enable_digital(False)


def test_screenshot(hw_scope: Infiniium) -> None:
    png = hw_scope.screenshot()
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    assert len(png) > 10_000


def test_bad_command_reports_error(hw_scope: Infiniium) -> None:
    from infiniium import InstrumentError

    with pytest.raises(InstrumentError) as ei:
        hw_scope.write(":TIMebase:SCALEE 1", validate=False)
    assert ei.value.errors[0][0] == -113
    assert hw_scope.read_errors() == []


def test_catalog_queries_accepted(hw_scope: Infiniium) -> None:
    """Every query-capable catalog entry that needs no argument is accepted by the firmware."""
    from infiniium import commands

    skip_words = (
        "DATA",
        "ERR",
        "TST",
        "SETup",
        "RESults",
        "STATus",
        "TEDGe",
        "VTIMe",
        "LEVel",
        "HTHReshold",
        "LTHReshold",
        "AND:SOURce",
        "THResholds",
        "DIRectory",
        "MEASure:",
        "LRN",
        "FUNCtion<N>",
    )
    bad: list[str] = []
    for p in commands.patterns():
        e = commands.lookup(p.replace("[", "").replace("]", "").replace("<N>", "1"))
        if e is None or not e.query or any(w in p for w in skip_words):
            continue
        h = p.replace("[", "").replace("]", "").replace("<N>", "1") + "?"
        if p.startswith(":POD"):
            continue
        try:
            hw_scope.query(h)
        except Exception as exc:
            bad.append(f"{h}: {exc}")
    assert not bad, "\n".join(bad)
