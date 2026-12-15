"""Expected SCPI for each API call. Check the Programmer's Guide before changing one."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from infiniium import Infiniium, ValidationError
from infiniium.testing import RecordingTransport

Case = tuple[str, Callable[[Infiniium], Any], list[str]]

WRITE_CASES: list[Case] = [
    # channels
    ("ch display", lambda s: setattr(s.ch2, "display", True), [":CHANnel2:DISPlay 1"]),
    ("ch scale", lambda s: setattr(s.ch1, "scale", 0.5), [":CHANnel1:SCALe 0.5"]),
    ("ch range", lambda s: setattr(s.ch3, "range", 8), [":CHANnel3:RANGe 8"]),
    ("ch offset", lambda s: setattr(s.ch4, "offset", -1.25), [":CHANnel4:OFFSet -1.25"]),
    ("ch input short", lambda s: setattr(s.ch1, "input", "dc50"), [":CHANnel1:INPut DC50"]),
    ("ch input long", lambda s: setattr(s.ch1, "input", "DCFifty"), [":CHANnel1:INPut DCFIFTY"]),
    ("ch invert", lambda s: setattr(s.ch1, "invert", False), [":CHANnel1:INVert 0"]),
    ("ch label", lambda s: setattr(s.ch1, "label", "VBUS"), [':CHANnel1:LABel "VBUS"']),
    ("ch units", lambda s: setattr(s.ch2, "units", "amp"), [":CHANnel2:UNITs AMPERE"]),
    ("ch bwl off", lambda s: setattr(s.ch1, "bandwidth_limit", False), [":CHANnel1:BWLimit 0"]),
    ("ch bwl 20M", lambda s: setattr(s.ch1, "bandwidth_limit", 20e6), [":CHANnel1:BWLimit 20000000"]),
    ("ch probe", lambda s: s.ch1.set_probe(10), [":CHANnel1:PROBe 10,RAT"]),
    ("ch probe dB", lambda s: s.ch1.set_probe(20, "dec"), [":CHANnel1:PROBe 20,DEC"]),
    (
        "ch ext probe",
        lambda s: s.ch2.configure_external_probe(1.0, "AMPere"),
        [
            ":CHANnel2:PROBe:EXTernal 1",
            ":CHANnel2:PROBe:EXTernal:GAIN 1,RAT",
            ":CHANnel2:PROBe:EXTernal:UNITs AMPERE",
            ":CHANnel2:PROBe:EXTernal:OFFSet 0",
        ],
    ),
    ("ch autozero", lambda s: s.ch2.autozero_probe(), [":CHANnel2:PROBe:AUTozero"]),
    (
        "ch setup",
        lambda s: s.ch1.setup(scale=1, offset=2.5),
        [":CHANnel1:DISPlay 1", ":CHANnel1:SCALe 1", ":CHANnel1:OFFSet 2.5"],
    ),
    # digital
    ("dig enable", lambda s: s.enable_digital(), [":ENABle DIGital"]),
    ("dig disable", lambda s: s.enable_digital(False), [":DISable DIGital"]),
    ("dig display", lambda s: setattr(s.digital(7), "display", True), [":DIGital7:DISPlay 1"]),
    ("dig thr preset", lambda s: setattr(s.digital(0), "threshold", "cmos33"), [":DIGital0:THReshold CMOS33"]),
    ("dig thr volts", lambda s: setattr(s.digital(15), "threshold", 0.9), [":DIGital15:THReshold 0.9"]),
    # timebase
    ("tb scale", lambda s: setattr(s.timebase, "scale", 1e-6), [":TIMebase:SCALe 1E-06"]),
    ("tb position", lambda s: setattr(s.timebase, "position", 5e-6), [":TIMebase:POSition 5E-06"]),
    ("tb reference", lambda s: setattr(s.timebase, "reference", "left"), [":TIMebase:REFerence LEFT"]),
    ("tb ref pct", lambda s: setattr(s.timebase, "reference_percent", 10), [":TIMebase:REFerence:PERCent 10"]),
    ("tb roll", lambda s: setattr(s.timebase, "roll", False), [":TIMebase:ROLL:ENABle 0"]),
    # trigger
    (
        "trig edge",
        lambda s: s.trigger.edge("CHAN1", level=2.5, slope="NEG"),
        [
            ":TRIGger:MODE EDGE",
            ":TRIGger:EDGE:SOURce CHAN1",
            ":TRIGger:EDGE:SLOPe NEGATIVE",
            ":TRIGger:LEVel CHAN1,2.5",
            ":TRIGger:SWEep TRIGGERED",
        ],
    ),
    (
        "trig edge aux",
        lambda s: s.trigger.edge("AUX", sweep=None),
        [":TRIGger:MODE EDGE", ":TRIGger:EDGE:SOURce AUX", ":TRIGger:EDGE:SLOPe POSITIVE"],
    ),
    ("trig sweep", lambda s: setattr(s.trigger, "sweep", "auto"), [":TRIGger:SWEep AUTO"]),
    ("trig holdoff", lambda s: setattr(s.trigger, "holdoff", 1e-6), [":TRIGger:HOLDoff 1E-06"]),
    (
        "trig glitch",
        lambda s: s.trigger.glitch(2, 5e-9),
        [
            ":TRIGger:MODE GLITCH",
            ":TRIGger:GLITch:SOURce CHAN2",
            ":TRIGger:GLITch:POLarity POSITIVE",
            ":TRIGger:GLITch:WIDTh 5E-09",
        ],
    ),
    (
        "trig pwidth",
        lambda s: s.trigger.pulse_width(1, 1e-6, "lth"),
        [
            ":TRIGger:MODE PWIDTH",
            ":TRIGger:PWIDth:SOURce CHAN1",
            ":TRIGger:PWIDth:DIRection LTHAN",
            ":TRIGger:PWIDth:POLarity POSITIVE",
            ":TRIGger:PWIDth:WIDTh 1E-06",
        ],
    ),
    ("trig force", lambda s: s.trigger.force(), ["*TRG"]),
    # acquire
    ("acq srate", lambda s: setattr(s.acquire, "sample_rate", 20e9), [":ACQuire:SRATe:ANALog 20000000000"]),
    ("acq srate max", lambda s: setattr(s.acquire, "sample_rate", "max"), [":ACQuire:SRATe:ANALog MAX"]),
    ("acq points", lambda s: setattr(s.acquire, "points", 1_000_000), [":ACQuire:POINts:ANALog 1000000"]),
    ("acq points auto", lambda s: setattr(s.acquire, "points", "AUTO"), [":ACQuire:POINts:ANALog AUTO"]),
    ("acq mode", lambda s: setattr(s.acquire, "mode", "hres"), [":ACQuire:MODE HRESOLUTION"]),
    ("acq average", lambda s: s.acquire.setup(average=64), [":ACQuire:AVERage:COUNt 64", ":ACQuire:AVERage 1"]),
    ("acq average off", lambda s: s.acquire.setup(average=0), [":ACQuire:AVERage 0"]),
    # root
    ("run", lambda s: s.run(), [":RUN"]),
    ("stop", lambda s: s.stop(), [":STOP"]),
    ("view", lambda s: s.view("FUNC2"), [":VIEW FUNC2"]),
    ("blank", lambda s: s.blank(3), [":BLANk CHAN3"]),
    ("cdisplay", lambda s: s.clear_display(), [":CDISplay"]),
    # functions
    ("func multiply", lambda s: s.function(1).multiply(1, 2), [":FUNCtion1:MULTiply CHAN1,CHAN2"]),
    ("func integrate", lambda s: s.function(2).integrate("CHAN2"), [":FUNCtion2:INTegrate CHAN2"]),
    ("func add const", lambda s: s.function(3).add(1, 0.5), [":FUNCtion3:ADD CHAN1,0.5"]),
    # measure
    ("meas add", lambda s: s.measure.add("VMAX", 1), [":MEASure:VMAX CHAN1"]),
    ("meas clear", lambda s: s.measure.clear(), [":MEASure:CLEar"]),
    (
        "meas thr pct",
        lambda s: s.measure.set_thresholds_percent(1),
        [":MEASure:THResholds:METHod CHAN1,PERCent", ":MEASure:THResholds:PERCent CHAN1,90,50,10"],
    ),
    # disk
    (
        "disk save wf",
        lambda s: s.disk.save_waveform(1, "C:\\tmp\\w", "csv"),
        [':DISK:SAVE:WAVeform CHAN1,"C:\\tmp\\w",CSV,ON'],
    ),
    ("disk save setup", lambda s: s.disk.save_setup("a.set"), [':DISK:SAVE:SETup "a.set"']),
    # markers
    (
        "marker track",
        lambda s: s.marker(1).track(3, 1e-6, "I"),
        [
            ":MARKer1:ENABle 0",
            ":MARKer1:TYPE TRACK",
            ":MARKer1:SOURce CHAN3",
            ":MARKer1:ENABle 1",
            ':MARKer1:NAME "I"',
            ":MARKer1:X:POSition 1E-06",
        ],
    ),
    (
        "marker hline",
        lambda s: s.marker(4).horizontal_line("CHAN2", 4.6),
        [
            ":MARKer4:ENABle 0",
            ":MARKer4:TYPE YMANUAL",
            ":MARKer4:SOURce CHAN2",
            ":MARKer4:ENABle 1",
            ":MARKer4:Y:POSition 4.6",
        ],
    ),
    ("marker delta", lambda s: s.marker(2).delta_to(s.marker(3)), [":MARKer2:DELTa MARKer3,1"]),
    ("markers off", lambda s: s.markers_off(2), [":MARKer1:ENABle 0", ":MARKer2:ENABle 0"]),
    # system
    ("preset", lambda s: s.system.preset(), [":SYSTem:PRESet DEFault"]),
]


@pytest.mark.parametrize(("name", "action", "expected"), WRITE_CASES, ids=[c[0] for c in WRITE_CASES])
def test_writes(
    scope: Infiniium, rec: RecordingTransport, name: str, action: Callable[[Infiniium], Any], expected: list[str]
) -> None:
    action(scope)
    assert rec.writes == expected


READ_CASES: list[tuple[str, Callable[[Infiniium], Any], Callable[[Infiniium], Any], Any]] = [
    ("scale", lambda s: setattr(s.ch1, "scale", 0.25), lambda s: s.ch1.scale, 0.25),
    ("range derives scale", lambda s: setattr(s.ch1, "range", 4), lambda s: s.ch1.scale, 0.5),
    ("input", lambda s: setattr(s.ch1, "input", "DCFifty"), lambda s: s.ch1.input, "DC50"),
    ("label", lambda s: setattr(s.ch1, "label", 'say "hi"'), lambda s: s.ch1.label, 'say "hi"'),
    ("probe", lambda s: s.ch1.set_probe(10), lambda s: s.ch1.probe, (10.0, "RATIO")),
    ("bwl", lambda s: setattr(s.ch1, "bandwidth_limit", 200e6), lambda s: s.ch1.bandwidth_limit, 200e6),
    ("reference", lambda s: setattr(s.timebase, "reference", "CENTer"), lambda s: s.timebase.reference, "CENTER"),
    ("ref pct", lambda s: setattr(s.timebase, "reference_percent", 20), lambda s: s.timebase.reference_percent, 20),
    ("slope", lambda s: setattr(s.trigger, "edge_slope", "EITH"), lambda s: s.trigger.edge_slope, "EITHER"),
    ("mode", lambda s: setattr(s.acquire, "mode", "RTIMe"), lambda s: s.acquire.mode, "RTIME"),
    ("level", lambda s: s.trigger.set_level(2, 1.2), lambda s: s.trigger.level(2), 1.2),
    ("srate", lambda s: setattr(s.acquire, "sample_rate", 5e9), lambda s: s.acquire.sample_rate, 5e9),
    ("bool", lambda s: setattr(s.ch3, "display", True), lambda s: s.is_on(3), True),
    (
        "marker x",
        lambda s: s.marker(2).vertical_line(1, 2e-6),
        lambda s: (s.marker(2).x, s.marker(2).type),
        (2e-6, "XMANUAL"),
    ),
    ("marker src", lambda s: s.marker(5).track("CHANnel3", 0), lambda s: s.marker(5).source, "CHAN3"),
]


@pytest.mark.parametrize(("name", "setter", "getter", "value"), READ_CASES, ids=[c[0] for c in READ_CASES])
def test_roundtrip(
    scope: Infiniium, name: str, setter: Callable[[Infiniium], Any], getter: Callable[[Infiniium], Any], value: Any
) -> None:
    setter(scope)
    assert getter(scope) == value


REJECT_CASES: list[tuple[str, Callable[[Infiniium], Any]]] = [
    ("channel 0", lambda s: s.channel(0)),
    ("channel 5", lambda s: s.channel(5)),
    ("digital 16", lambda s: s.digital(16)),
    ("function 17", lambda s: s.function(17)),
    ("marker 0", lambda s: s.marker(0)),
    ("marker 61", lambda s: s.marker(61)),
    ("marker type", lambda s: setattr(s.marker(1), "type", "DIAGONAL")),
    ("negative scale", lambda s: setattr(s.ch1, "scale", -1)),
    ("zero scale", lambda s: setattr(s.ch1, "scale", 0)),
    ("nan offset", lambda s: setattr(s.ch1, "offset", float("nan"))),
    ("text scale", lambda s: setattr(s.ch1, "scale", "big")),
    ("bad input", lambda s: setattr(s.ch1, "input", "DC75")),
    ("bad bwl", lambda s: setattr(s.ch1, "bandwidth_limit", 1e6)),
    ("label too long", lambda s: setattr(s.ch1, "label", "x" * 17)),
    ("label non-ascii", lambda s: setattr(s.ch1, "label", "µA")),
    ("probe ratio", lambda s: s.ch1.set_probe(5000)),
    ("tb too fast", lambda s: setattr(s.timebase, "scale", 1e-13)),
    ("ref pct", lambda s: setattr(s.timebase, "reference_percent", 101)),
    ("ref pct float", lambda s: setattr(s.timebase, "reference_percent", 10.5)),
    ("avg count", lambda s: setattr(s.acquire, "average_count", 1)),
    ("bool from int", lambda s: setattr(s.ch1, "display", 2)),
    ("srate keyword", lambda s: setattr(s.acquire, "sample_rate", "FAST")),
    ("srate bool", lambda s: setattr(s.acquire, "sample_rate", True)),
    ("slope", lambda s: setattr(s.trigger, "edge_slope", "UP")),
    ("bad source", lambda s: s.view("CHAN9")),
    ("bad source name", lambda s: s.view("VBUS")),
    ("pwidth too short", lambda s: s.trigger.pulse_width(1, 1e-12)),
    ("digital trig level", lambda s: s.trigger.set_level("DIG1", 1.0)),
    ("bad pod", lambda s: s.waveform.fetch_digital(3)),
]


@pytest.mark.parametrize(("name", "action"), REJECT_CASES, ids=[c[0] for c in REJECT_CASES])
def test_rejected_locally(
    scope: Infiniium, rec: RecordingTransport, name: str, action: Callable[[Infiniium], Any]
) -> None:
    """Bad values never reach the instrument."""
    with pytest.raises(ValidationError):
        action(scope)
    assert rec.writes == []


def test_readonly(scope: Infiniium) -> None:
    with pytest.raises(AttributeError):
        scope.ch1.probe_id = "x"  # type: ignore[misc]
    assert scope.ch1.probe_id == "No Probe"


def test_channels_list(scope: Infiniium) -> None:
    assert [c.n for c in scope.channels] == [1, 2, 3, 4]
    assert scope.channel(1) is scope.ch1
