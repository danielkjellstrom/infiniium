"""Channels, timebase, trigger, acquire, waveform, measure, math, display, disk, system."""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

import numpy as np

from ._props import (
    EnumSpec,
    Node,
    bool_setting,
    enum_setting,
    float_or_keyword_setting,
    float_setting,
    int_setting,
    string_setting,
)
from .errors import ProtocolError, ValidationError
from .ieee488 import (
    format_number,
    is_invalid_measurement,
    parse_csv,
    parse_number,
    quote_string,
    unquote_string,
)
from .sources import normalize_source
from .waveform import Preamble, Waveform, raw_to_values, time_axis

if TYPE_CHECKING:  # pragma: no cover
    from .scope import Infiniium


class Channel(Node):
    """Analog input channel ``n`` (1-4). Get one with ``scope.channel(1)`` or ``scope.ch1``."""

    def __init__(self, scope: Infiniium, n: int) -> None:
        super().__init__(scope, n=n)
        self.n = n
        self.name = f"CHAN{n}"

    display = bool_setting(":CHANnel{n}:DISPlay", "Channel shown and acquired.")
    scale = float_setting(":CHANnel{n}:SCALe", "Vertical scale in units/div.", positive=True)
    range = float_setting(":CHANnel{n}:RANGe", "Full-scale vertical range in units (8 div).", positive=True)
    offset = float_setting(":CHANnel{n}:OFFSet", "Value at screen centre, in channel units.")
    input = enum_setting(
        ":CHANnel{n}:INPut",
        ("DC", "DC50", "DCFifty", "AC", "LFR1", "LFR2"),
        "Input coupling/impedance: DC (1 MOhm), DC50 (50 Ohm), AC (1 MOhm), LFR1/LFR2.",
    )
    invert = bool_setting(":CHANnel{n}:INVert", "Invert the channel.")
    label = string_setting(":CHANnel{n}:LABel", "Channel label (<= 16 chars).", max_len=16)
    units = enum_setting(":CHANnel{n}:UNITs", ("VOLT", "AMPere", "WATT", "UNKNown"), "Vertical units.")
    probe_id = string_setting(":CHANnel{n}:PROBe:ID", "Identified probe model.", readonly=True)
    probe_skew = float_setting(":CHANnel{n}:PROBe:SKEW", "Probe skew in seconds.", lo=-1e-3, hi=1e-3)
    external_probe = bool_setting(":CHANnel{n}:PROBe:EXTernal", "Use external (user-defined) probe scaling.")

    @property
    def bandwidth_limit(self) -> float:
        """Hardware BW limit in Hz on S-Series: 0 (off), 20e6 or 200e6."""
        return parse_number(self._query(self._h(":CHANnel{n}:BWLimit?")))

    @bandwidth_limit.setter
    def bandwidth_limit(self, value: float | bool | str) -> None:
        if value in (False, 0, "OFF", "off", None):
            arg = "0"
        else:
            v = float(value)
            if v not in (20e6, 200e6):
                raise ValidationError("bandwidth_limit must be 0/False, 20e6 or 200e6 on S-Series")
            arg = format_number(v)
        self._write(self._h(":CHANnel{n}:BWLimit ") + arg)

    @property
    def probe(self) -> tuple[float, str]:
        """Probe attenuation as ``(factor, "RATIO"|"DECIBEL")``."""
        f = parse_csv(self._query(self._h(":CHANnel{n}:PROBe?")))
        unit = f[1].upper() if len(f) > 1 else "RAT"
        return parse_number(f[0]), ("DECIBEL" if unit.startswith("DEC") else "RATIO")

    def set_probe(self, attenuation: float, unit: str = "RATio") -> None:
        """Set probe attenuation, e.g. ``set_probe(10)`` for a 10:1 probe."""
        u = EnumSpec(("RATio", "DECibel")).canonical(unit)
        a = float(attenuation)
        if u == "RATIO" and not 0.0001 <= a <= 1000:
            raise ValidationError("Probe ratio must be 0.0001..1000")
        if u == "DECIBEL" and not -80 <= a <= 60:
            raise ValidationError("Probe dB must be -80..60")
        self._write(self._h(":CHANnel{n}:PROBe ") + f"{format_number(a)},{u[:3]}")

    def configure_external_probe(self, gain: float, units: str = "VOLT", offset: float = 0.0) -> None:
        """User-defined probe scaling. ``gain`` is a ratio: displayed value = input volts x gain.

        A probe giving 10 mV/A needs ``gain=100, units="AMPere"``; 1 V/A needs ``gain=1``.
        """
        u = EnumSpec(("VOLT", "AMPere", "WATT", "UNKNown")).canonical(units)
        self.external_probe = True
        self._write(self._h(":CHANnel{n}:PROBe:EXTernal:GAIN ") + f"{format_number(float(gain))},RAT")
        self._write(self._h(":CHANnel{n}:PROBe:EXTernal:UNITs ") + u)
        self._write(self._h(":CHANnel{n}:PROBe:EXTernal:OFFSet ") + format_number(float(offset)))

    def autozero_probe(self) -> None:
        """Degauss / offset-zero a current probe (e.g. N2893A). Remove the conductor first."""
        self._write(self._h(":CHANnel{n}:PROBe:AUTozero"))

    def show(self) -> None:
        self.display = True

    def hide(self) -> None:
        self.display = False

    def setup(
        self,
        scale: float | None = None,
        offset: float | None = None,
        input: str | None = None,
        probe: float | None = None,
        bandwidth_limit: float | None = None,
        label: str | None = None,
        display: bool = True,
    ) -> Channel:
        """Configure several settings at once (only the ones given are sent)."""
        self.display = display
        if probe is not None:
            self.set_probe(probe)
        if input is not None:
            self.input = input
        if scale is not None:
            self.scale = scale
        if offset is not None:
            self.offset = offset
        if bandwidth_limit is not None:
            self.bandwidth_limit = bandwidth_limit
        if label is not None:
            self.label = label
        return self

    def __repr__(self) -> str:
        return f"<Channel {self.n}>"


class DigitalChannel(Node):
    """Digital input ``D<n>`` (0-15) on MSO models."""

    def __init__(self, scope: Infiniium, n: int) -> None:
        super().__init__(scope, n=n)
        self.n = n
        self.name = f"DIG{n}"

    display = bool_setting(":DIGital{n}:DISPlay", "Digital channel shown.")
    label = string_setting(":DIGital{n}:LABel", "Label (<= 16 chars).", max_len=16)

    @property
    def threshold(self) -> float | str:
        """Logic threshold: volts, or a preset (CMOS50, CMOS33, CMOS25, ECL, PECL, TTL)."""
        t = self._query(self._h(":DIGital{n}:THReshold?"))
        try:
            return parse_number(t)
        except ProtocolError:
            return unquote_string(t).upper()

    @threshold.setter
    def threshold(self, value: float | str) -> None:
        if isinstance(value, str):
            arg = EnumSpec(("CMOS50", "CMOS33", "CMOS25", "ECL", "PECL", "TTL")).canonical(value)
        else:
            arg = format_number(float(value))
        self._write(self._h(":DIGital{n}:THReshold ") + arg)

    def __repr__(self) -> str:
        return f"<DigitalChannel D{self.n}>"


class Timebase(Node):
    scale = float_setting(":TIMebase:SCALe", "Seconds per division (5 ps .. 20 s).", lo=5e-12, hi=20.0)
    range = float_setting(":TIMebase:RANGe", "Full-scale time (10 div), seconds.", lo=50e-12, hi=200.0)
    position = float_setting(":TIMebase:POSition", "Time from trigger to the reference point, seconds.")
    reference = enum_setting(":TIMebase:REFerence", ("LEFT", "CENTer", "RIGHt"), "Reference point.")
    reference_percent = int_setting(":TIMebase:REFerence:PERCent", "Reference point 0..100 % from left.", lo=0, hi=100)
    roll = bool_setting(":TIMebase:ROLL:ENABle", "Roll mode.")

    def setup(
        self, scale: float | None = None, position: float | None = None, reference: str | None = None
    ) -> Timebase:
        if reference is not None:
            self.reference = reference
        if scale is not None:
            self.scale = scale
        if position is not None:
            self.position = position
        return self


_SLOPES = ("POSitive", "NEGative", "EITHer")


class Trigger(Node):
    mode = enum_setting(
        ":TRIGger:MODE",
        (
            "EDGE",
            "GLITch",
            "PATTern",
            "STATe",
            "DELay",
            "TIMeout",
            "TV",
            "COMM",
            "RUNT",
            "SEQuence",
            "SHOLd",
            "TRANsition",
            "WINDow",
            "PWIDth",
            "ADVanced",
        ),
        "Trigger type.",
    )
    sweep = enum_setting(":TRIGger:SWEep", ("AUTO", "TRIGgered", "SINGle"), "AUTO forces triggers; TRIGGERED waits.")
    holdoff = float_setting(":TRIGger:HOLDoff", "Holdoff time, 100 ns .. 10 s.", lo=100e-9, hi=10.0)
    edge_source = enum_setting(
        ":TRIGger:EDGE:SOURce",
        tuple(f"CHANnel{i}" for i in range(1, 5)) + tuple(f"DIGital{i}" for i in range(16)) + ("AUX", "LINE"),
        "Edge trigger source.",
    )
    edge_slope = enum_setting(":TRIGger:EDGE:SLOPe", _SLOPES, "Edge trigger slope.")
    edge_coupling = enum_setting(":TRIGger:EDGE:COUPling", ("AC", "DC", "LFReject", "HFReject"), "Edge coupling.")

    def level(self, source: str | int) -> float:
        """Trigger level for ``source`` (channel or AUX), volts."""
        src = "AUX" if str(source).upper().startswith("AUX") else normalize_source(source)
        return parse_number(self._query(f":TRIGger:LEVel? {src}"))

    def set_level(self, source: str | int, level: float) -> None:
        src = "AUX" if str(source).upper().startswith("AUX") else normalize_source(source)
        if src.startswith("DIG"):
            raise ValidationError("Digital channel levels are set with DigitalChannel.threshold")
        self._write(f":TRIGger:LEVel {src},{format_number(float(level))}")

    def edge(
        self,
        source: str | int = 1,
        level: float | None = None,
        slope: str = "POSitive",
        coupling: str | None = None,
        sweep: str | None = "TRIGgered",
    ) -> Trigger:
        """Set up an edge trigger in one call."""
        src = "AUX" if str(source).upper().startswith("AUX") else normalize_source(source)
        self.mode = "EDGE"
        self._write(f":TRIGger:EDGE:SOURce {src}")
        self.edge_slope = slope
        if coupling is not None:
            self.edge_coupling = coupling
        if level is not None and not src.startswith("DIG"):
            self.set_level(src, level)
        if sweep is not None:
            self.sweep = sweep
        return self

    def glitch(
        self, source: str | int, width: float, polarity: str = "POSitive", level: float | None = None
    ) -> Trigger:
        """Trigger on pulses narrower than ``width`` seconds."""
        src = normalize_source(source)
        self.mode = "GLITch"
        self._write(f":TRIGger:GLITch:SOURce {src}")
        self._write(f":TRIGger:GLITch:POLarity {EnumSpec(('POSitive', 'NEGative')).canonical(polarity)}")
        self._write(f":TRIGger:GLITch:WIDTh {format_number(float(width))}")
        if level is not None:
            self.set_level(src, level)
        return self

    def pulse_width(
        self,
        source: str | int,
        width: float,
        direction: str = "GTHan",
        polarity: str = "POSitive",
        level: float | None = None,
    ) -> Trigger:
        """Trigger on pulses wider (GTHAN) or narrower (LTHAN) than ``width`` seconds."""
        src = normalize_source(source)
        if not 250e-12 <= float(width) <= 10.0:
            raise ValidationError("Pulse width must be 250 ps .. 10 s")
        self.mode = "PWIDth"
        self._write(f":TRIGger:PWIDth:SOURce {src}")
        self._write(f":TRIGger:PWIDth:DIRection {EnumSpec(('GTHan', 'LTHan')).canonical(direction)}")
        self._write(f":TRIGger:PWIDth:POLarity {EnumSpec(('POSitive', 'NEGative')).canonical(polarity)}")
        self._write(f":TRIGger:PWIDth:WIDTh {format_number(float(width))}")
        if level is not None:
            self.set_level(src, level)
        return self

    def force(self) -> None:
        """Force a trigger now (``*TRG``)."""
        self._write("*TRG")


class Acquire(Node):
    mode = enum_setting(
        ":ACQuire:MODE",
        ("RTIMe", "ETIMe", "PDETect", "HRESolution", "SEGMented", "SEGPdetect", "SEGHres"),
        "Acquisition mode (RTIME = normal real time).",
    )
    sample_rate = float_or_keyword_setting(
        ":ACQuire:SRATe:ANALog", ("AUTO", "MAX"), "Analog sample rate (Sa/s), AUTO or MAX.", lo=1.0
    )
    sample_rate_auto = bool_setting(":ACQuire:SRATe:ANALog:AUTO", "Automatic sample rate.")
    digital_sample_rate = float_or_keyword_setting(
        ":ACQuire:SRATe:DIGital", ("AUTO", "MAX"), "Digital sample rate (Sa/s).", lo=1.0
    )
    points = float_or_keyword_setting(":ACQuire:POINts:ANALog", ("AUTO",), "Analog memory depth, or AUTO.", lo=1.0)
    points_auto = bool_setting(":ACQuire:POINts:AUTO", "Automatic memory depth.")
    average = bool_setting(":ACQuire:AVERage", "Averaging on/off.")
    average_count = int_setting(":ACQuire:AVERage:COUNt", "Number of averages, 2..65534.", lo=2, hi=65534)
    bandwidth = float_or_keyword_setting(
        ":ACQuire:BANDwidth", ("AUTO", "MAX"), "Acquisition (DSP) bandwidth, Hz.", lo=1.0
    )
    interpolate = enum_setting(
        ":ACQuire:INTerpolate",
        ("ON", "OFF", "1", "0", "INT1", "INT2", "INT4", "INT8", "INT16"),
        "Sin(x)/x interpolation.",
    )
    hres = enum_setting(
        ":ACQuire:HRESolution",
        ("AUTO", "BITS9", "BITS10", "BITS11", "BITS12", "BITF11", "BITF12", "BITF13", "BITF14", "BITF15", "BITF16"),
        "High-resolution bits (with mode HRESOLUTION).",
    )
    complete = int_setting(":ACQuire:COMPlete", "Completion criterion %, 0..100.", lo=0, hi=100)
    segments = int_setting(":ACQuire:SEGMented:COUNt", "Number of segments in SEGMENTED mode.", lo=2)

    def setup(
        self,
        sample_rate: float | str | None = None,
        points: int | str | None = None,
        mode: str | None = None,
        average: int | None = None,
    ) -> Acquire:
        """Common acquisition settings. ``average=N`` turns averaging on with N averages, 0/1 turns it off."""
        if mode is not None:
            self.mode = mode
        if sample_rate is not None:
            self.sample_rate = sample_rate
        if points is not None:
            self.points = points
        if average is not None:
            if average >= 2:
                self.average_count = average
                self.average = True
            else:
                self.average = False
        return self


class WaveformSubsystem(Node):
    """Transfer of captured data. The main entry point is :meth:`fetch`."""

    @property
    def source(self) -> str:
        """Currently selected source, e.g. ``"CHAN1"``."""
        return normalize_source(unquote_string(self._query(":WAVeform:SOURce?")))

    format = enum_setting(":WAVeform:FORMat", ("ASCii", "BINary", "BYTE", "WORD", "FLOat"), "Transfer format.")
    byte_order = enum_setting(":WAVeform:BYTeorder", ("MSBFirst", "LSBFirst"), "Byte order for WORD data.")
    streaming = bool_setting(":WAVeform:STReaming", "Indefinite-length block transfers (for >1 GB records).")
    view = enum_setting(":WAVeform:VIEW", ("ALL", "MAIN", "WINDow"), "Which part of the record DATA returns.")
    points = int_setting(":WAVeform:POINts", "Points in the selected source.", readonly=True)
    type = enum_setting(
        ":WAVeform:TYPE", ("RAW", "AVER", "VHIS", "HHIS", "INT", "DIGITAL", "PDET"), "Data type.", readonly=True
    )

    def select(self, source: str | int) -> str:
        src = normalize_source(source)
        self._write(f":WAVeform:SOURce {src}")
        return src

    def preamble(self, source: str | int | None = None) -> Preamble:
        if source is not None:
            self.select(source)
        return Preamble.parse(self._query(":WAVeform:PREamble?"))

    def fetch(
        self,
        source: str | int = 1,
        fmt: str = "WORD",
        start: int | None = None,
        size: int | None = None,
        chunk_points: int | None = 10_000_000,
        view: str | None = "ALL",
    ) -> Waveform:
        """Read one source from the last acquisition as a :class:`Waveform`.

        Stop or single-acquire first (see ``scope.capture``); in RUN mode data and
        preamble may not match.

        Args:
            source: ``1``..``4``, ``"CHAN1"``, ``"FUNC1"``, ``"WMEM1"``, ``"POD1"``...
            fmt: ``"WORD"`` (16-bit, recommended), ``"BYTE"`` (8-bit, half the bytes) or ``"ASCII"``.
            start, size: optional 1-based first point and point count.
            chunk_points: split big records into several ``:WAVeform:DATA? start,size`` reads.
            view: ``"ALL"`` (whole record) / ``"MAIN"`` / ``"WINDOW"``, or None to leave as is.
        """
        fmt_u = EnumSpec(("WORD", "BYTE", "ASCii")).canonical(fmt)
        src = self.select(source)
        if view is not None:
            self.view = view
        self.streaming = False
        self.format = fmt_u
        if fmt_u == "WORD":
            self.byte_order = "LSBFirst"
        pre = self.preamble()
        total = pre.points
        first = 1 if start is None else int(start)
        count = total - first + 1 if size is None else int(size)
        if first < 1 or count < 0 or first - 1 + count > max(total, 0):
            raise ValidationError(f"start/size out of range for {total} points")
        if count == 0:
            empty = np.zeros(0)
            return Waveform(src, empty, empty, pre, None)

        if fmt_u == "ASCII":
            text = self._query(
                ":WAVeform:DATA?" if (start is None and size is None) else f":WAVeform:DATA? {first},{count}"
            )
            vals = np.array([float(x) for x in text.strip().strip(",").split(",") if x.strip()], dtype=np.float64)
            vals[np.abs(vals) >= 9.9e37] = np.nan
            t = time_axis(vals.size + first - 1, pre)[first - 1 :]
            return Waveform(src, t, vals, pre, None)

        dtype = np.dtype("<i2") if fmt_u == "WORD" else np.dtype("i1")
        bytes_needed = count * dtype.itemsize
        parts: list[np.ndarray] = []
        with self._scope.temporary_timeout(max(self._scope.timeout, 10.0 + bytes_needed / 5e6)):
            if (chunk_points is None or count <= chunk_points) and start is None and size is None:
                parts.append(np.frombuffer(self._scope.query_block(":WAVeform:DATA?"), dtype=dtype))
            else:
                step = count if chunk_points is None else int(chunk_points)
                pos = first
                end = first + count
                while pos < end:
                    n = min(step, end - pos)
                    parts.append(np.frombuffer(self._scope.query_block(f":WAVeform:DATA? {pos},{n}"), dtype=dtype))
                    pos += n
        raw = np.concatenate(parts) if len(parts) > 1 else parts[0]
        if raw.size != count:
            count = raw.size
        y = raw_to_values(raw, pre)
        t = pre.x_origin + (np.arange(count, dtype=np.float64) + (first - 1) - pre.x_reference) * pre.x_increment
        return Waveform(src, t, y, pre, raw.copy())

    def fetch_many(self, sources: Sequence[str | int], **kwargs: Any) -> dict[str, Waveform]:
        return {normalize_source(s): self.fetch(s, **kwargs) for s in sources}

    def fetch_digital(self, pod: str | int = "POD1") -> tuple[np.ndarray, np.ndarray]:
        """Read a digital pod (``POD1`` = D0-D7, ``POD2`` = D8-D15, ``PODALL``).

        Returns ``(t, bits)`` where ``bits`` is an unsigned integer array; bit k of each value
        is digital channel k (relative to the pod).
        """
        src = f"POD{pod}" if isinstance(pod, int) else str(pod).upper()
        if src not in ("POD1", "POD2", "PODALL"):
            raise ValidationError("pod must be 1, 2, 'POD1', 'POD2' or 'PODALL'")
        self._write(f":WAVeform:SOURce {src}")
        self.streaming = False
        self.format = "WORD"
        self.byte_order = "LSBFirst"
        pre = self.preamble()
        raw = np.frombuffer(self._scope.query_block(":WAVeform:DATA?"), dtype="<u2").copy()
        return time_axis(raw.size, pre), raw


_MEAS_NAMES = {
    "vmax": "VMAX",
    "vmin": "VMIN",
    "vpp": "VPP",
    "vtop": "VTOP",
    "vbase": "VBASe",
    "vamplitude": "VAMPlitude",
    "frequency": "FREQuency",
    "period": "PERiod",
    "duty_cycle": "DUTYcycle",
    "rise_time": "RISetime",
    "fall_time": "FALLtime",
    "overshoot": "OVERshoot",
    "preshoot": "PREShoot",
    "pos_width": "PWIDth",
    "neg_width": "NWIDth",
}


class Measure(Node):
    """Scope-computed measurements. Invalid results (9.99999E+37) are returned as NaN.

    ``measure.vmax(1)`` queries without adding to the results pane;
    ``measure.add("VMAX", 1)`` installs it on screen (with statistics).
    """

    statistics = enum_setting(
        ":MEASure:STATistics",
        ("ON", "CURRent", "MAXimum", "MEAN", "MINimum", "STDDev", "COUNt"),
        "Which statistic single-value queries return (ON = all in RESults?).",
    )
    send_valid = bool_setting(":MEASure:SENDvalid", "Append result-state codes to answers.")

    def query(self, name: str, *args: Any) -> float:
        """Run ``:MEASure:<name>? <args>`` and return the value (NaN when invalid)."""
        arg = ",".join(normalize_source(a) if _looks_like_source(a) else str(a) for a in args)
        text = self._query(f":MEASure:{name}?" + (f" {arg}" if arg else ""))
        value = parse_number(parse_csv(text)[0])
        return float("nan") if is_invalid_measurement(value) else value

    def add(self, name: str, *args: Any) -> None:
        """Install a measurement in the results pane (``:MEASure:<name> <args>``)."""
        arg = ",".join(normalize_source(a) if _looks_like_source(a) else str(a) for a in args)
        self._write(f":MEASure:{name}" + (f" {arg}" if arg else ""))

    def clear(self) -> None:
        """Remove all measurements from the results pane."""
        self._write(":MEASure:CLEar")

    def results(self) -> list[dict[str, Any]]:
        """Parse ``:MEASure:RESults?`` into one dict per on-screen measurement.

        With ``statistics = "ON"`` each dict has the name (e.g. ``"V p-p(1)"``), current,
        min, max, mean, std_dev and count. Otherwise the scope sends values only, and
        each dict has ``name=None`` and the value selected by ``statistics``.
        """
        fields = parse_csv(self._query(":MEASure:RESults?"))
        out: list[dict[str, Any]] = []
        cur: dict[str, Any] | None = None
        nums: list[float] = []

        def flush() -> None:
            if cur is None:
                return
            keys: tuple[str, ...]
            if len(nums) >= 7:
                keys = ("current", "state", "min", "max", "mean", "std_dev", "count")
            elif len(nums) == 6:
                keys = ("current", "min", "max", "mean", "std_dev", "count")
            elif len(nums) == 2:
                keys = ("current", "state")
            else:
                keys = ("current",)
            for k, v in zip(keys, nums, strict=False):
                cur[k] = float("nan") if k != "count" and k != "state" and is_invalid_measurement(v) else v
            out.append(cur)

        for f in fields:
            if not f:
                continue
            try:
                nums.append(parse_number(f))
            except ProtocolError:  # a name starts a new record
                flush()
                cur = {"name": unquote_string(f)}
                nums = []
        flush()
        if cur is None:  # no names at all: statistics is off, values only
            return [{"name": None, "current": float("nan") if is_invalid_measurement(v) else v} for v in nums]
        return out

    def vavg(self, source: str | int = 1, interval: str = "DISPlay") -> float:
        """Average voltage over the display (DISPLAY) or one cycle (CYCLE)."""
        return self.query("VAVerage", EnumSpec(("DISPlay", "CYCLe")).canonical(interval)[:4], source)

    def vrms(self, source: str | int = 1, interval: str = "DISPlay", coupling: str = "DC") -> float:
        return self.query(
            "VRMS",
            EnumSpec(("DISPlay", "CYCLe")).canonical(interval)[:4],
            EnumSpec(("AC", "DC")).canonical(coupling),
            source,
        )

    def area(self, source: str | int = 1, interval: str = "DISPlay") -> float:
        """Area under the waveform (V*s, or A*s = charge for a current channel)."""
        return self.query("AREA", EnumSpec(("DISPlay", "CYCLe")).canonical(interval)[:4], source)

    def delta_time(self, source1: str | int, source2: str | int) -> float:
        return self.query("DELTatime", source1, source2)

    def value_at(self, time_s: float, source: str | int = 1) -> float:
        """Vertical value at ``time_s`` seconds from the trigger."""
        return self.query("VTIMe", format_number(float(time_s)), source)

    def set_thresholds_percent(
        self, source: str | int, upper: float = 90, middle: float = 50, lower: float = 10
    ) -> None:
        src = normalize_source(source)
        self._write(f":MEASure:THResholds:METHod {src},PERCent")
        self._write(
            f":MEASure:THResholds:PERCent {src},{format_number(upper)},{format_number(middle)},{format_number(lower)}"
        )

    def set_thresholds_absolute(self, source: str | int, upper: float, middle: float, lower: float) -> None:
        src = normalize_source(source)
        self._write(f":MEASure:THResholds:METHod {src},ABSolute")
        self._write(
            f":MEASure:THResholds:ABSolute {src},{format_number(upper)},{format_number(middle)},{format_number(lower)}"
        )


def _looks_like_source(a: Any) -> bool:
    if isinstance(a, bool):
        return False
    if isinstance(a, int):
        return True
    try:
        normalize_source(a)
        return True
    except ValidationError:
        return False


def _make_measure_method(scpi: str) -> Any:
    def method(self: Measure, source: str | int = 1) -> float:
        return self.query(scpi, source)

    method.__doc__ = f"``:MEASure:{scpi}? <source>`` - NaN if the scope cannot measure it."
    return method


for _py, _scpi in _MEAS_NAMES.items():
    setattr(Measure, _py, _make_measure_method(_scpi))


class Marker(Node):
    """Marker ``K`` (1-60). Get one with ``scope.marker(1)``.

    The scope only lets you change the type while the marker is disabled, so ``track``,
    ``vertical_line`` and ``horizontal_line`` disable, configure and re-enable it.
    """

    def __init__(self, scope: Infiniium, k: int) -> None:
        super().__init__(scope, n=k)
        self.k = k

    enabled = bool_setting(":MARKer{n}:ENABle", "Marker shown.")
    name = string_setting(":MARKer{n}:NAME", "Marker name shown on screen.")
    type = enum_setting(":MARKer{n}:TYPE", ("XMANual", "YMANual", "TRACk"), "XMANUAL, YMANUAL or TRACK.")
    x = float_setting(":MARKer{n}:X:POSition", "X position (usually seconds).")
    y = float_setting(":MARKer{n}:Y:POSition", "Y position (usually volts or amps).")

    @property
    def source(self) -> str:
        return normalize_source(unquote_string(self._query(self._h(":MARKer{n}:SOURce?"))))

    @source.setter
    def source(self, value: str | int) -> None:
        self._write(self._h(":MARKer{n}:SOURce ") + normalize_source(value))

    def _place(self, kind: str, source: str | int, name: str | None) -> None:
        self.enabled = False
        self.type = kind
        self.source = source
        self.enabled = True
        if name is not None:
            self.name = name

    def track(self, source: str | int, x: float, name: str | None = None) -> Marker:
        """Tracking marker on ``source`` at time ``x``; the scope shows the waveform value there."""
        self._place("TRACk", source, name)
        self.x = x
        return self

    def vertical_line(self, source: str | int, x: float, name: str | None = None) -> Marker:
        """Manual X marker (vertical line) at ``x``."""
        self._place("XMANual", source, name)
        self.x = x
        return self

    def horizontal_line(self, source: str | int, y: float, name: str | None = None) -> Marker:
        """Manual Y marker (horizontal line) at ``y``."""
        self._place("YMANual", source, name)
        self.y = y
        return self

    def delta_to(self, other: Marker, on: bool = True) -> None:
        """Show the delta between this marker and ``other`` (same type)."""
        self._write(self._h(":MARKer{n}:DELTa ") + f"MARKer{other.k},{'1' if on else '0'}")

    def __repr__(self) -> str:
        return f"<Marker {self.k}>"


class Function(Node):
    """Math function ``FUNC<n>`` (1-16)."""

    def __init__(self, scope: Infiniium, n: int) -> None:
        super().__init__(scope, n=n)
        self.n = n
        self.name = f"FUNC{n}"

    display = bool_setting(":FUNCtion{n}:DISPlay", "Function shown.")

    @property
    def definition(self) -> str:
        """Operation and operands, e.g. ``"MULT CHAN1,CHAN2"``.

        With headers off the scope only returns the operands, so this asks with headers on.
        """
        text = unquote_string(self._scope.query_with_header(self._h(":FUNCtion{n}?")))
        return re.sub(r"^:?FUNC\w*?\d+:", "", text).strip()

    def _op(self, op: str, *operands: Any) -> Function:
        args = ",".join(normalize_source(o) if _looks_like_source(o) else format_number(float(o)) for o in operands)
        self._write(self._h(":FUNCtion{n}:") + f"{op} {args}")
        return self

    def add(self, a: Any, b: Any) -> Function:
        return self._op("ADD", a, b)

    def subtract(self, a: Any, b: Any) -> Function:
        return self._op("SUBTract", a, b)

    def multiply(self, a: Any, b: Any) -> Function:
        """E.g. power = ``multiply(1, 2)`` with CHAN1 = volts and CHAN2 = amps."""
        return self._op("MULTiply", a, b)

    def divide(self, a: Any, b: Any) -> Function:
        return self._op("DIVide", a, b)

    def integrate(self, a: Any) -> Function:
        """Running integral, e.g. charge from a current channel."""
        return self._op("INTegrate", a)

    def differentiate(self, a: Any) -> Function:
        return self._op("DIFF", a)

    def absolute(self, a: Any) -> Function:
        return self._op("ABSolute", a)

    def invert(self, a: Any) -> Function:
        return self._op("INVert", a)

    def average(self, a: Any, count: int | None = None) -> Function:
        if count is None:
            return self._op("AVERage", a)
        self._write(self._h(":FUNCtion{n}:") + f"AVERage {normalize_source(a)},{int(count)}")
        return self

    def fft_magnitude(self, a: Any) -> Function:
        return self._op("FFTMagnitude", a)

    def set_vertical(self, offset: float, range_: float) -> None:
        """Manual vertical scaling of the function."""
        self._write(self._h(":FUNCtion{n}:VERTical MANual"))
        self._write(self._h(":FUNCtion{n}:VERTical:OFFSet ") + format_number(offset))
        self._write(self._h(":FUNCtion{n}:VERTical:RANGe ") + format_number(range_))

    def __repr__(self) -> str:
        return f"<Function {self.n}>"


class Display(Node):
    labels = bool_setting(":DISPlay:LABel", "Show channel labels.")

    def screenshot(
        self, path: str | None = None, fmt: str = "PNG", graticule_only: bool = False, inverted: bool = False
    ) -> bytes:
        """Grab the screen as an image (PNG by default). Saves to ``path`` if given."""
        f = EnumSpec(("PNG", "BMP", "JPG", "GIF", "TIF")).canonical(fmt)
        mode = "GRATicule" if graticule_only else "SCReen"
        args = f"{f},{mode}"
        if inverted:
            args += ",ON,INVert"
        with self._scope.temporary_timeout(max(self._scope.timeout, 30.0)):
            data = self._scope.query_block(f":DISPlay:DATA? {args}")
        if path:
            with open(path, "wb") as fh:
                fh.write(data)
        return data


class Disk(Node):
    """File operations on the scope's own disk (paths are on the scope, Windows style)."""

    def save_waveform(self, source: str | int, filename: str, fmt: str = "BIN", header: bool = True) -> None:
        f = EnumSpec(("BIN", "CSV", "INTernal", "TSV", "TXT", "H5", "H5INt", "MATlab")).canonical(fmt)
        self._write(
            f":DISK:SAVE:WAVeform {normalize_source(source)},{quote_string(filename)},{f},{'ON' if header else 'OFF'}"
        )

    def save_setup(self, filename: str) -> None:
        self._write(f":DISK:SAVE:SETup {quote_string(filename)}")

    def save_image(self, filename: str, fmt: str = "PNG") -> None:
        f = EnumSpec(("BMP", "GIF", "TIF", "JPEG", "PNG")).canonical(fmt)
        self._write(f":DISK:SAVE:IMAGe {quote_string(filename)},{f}")

    def load(self, filename: str, destination: str | None = None) -> None:
        """Load a setup (.set) or a waveform into ``WMEM<n>``."""
        cmd = f":DISK:LOAD {quote_string(filename)}"
        if destination:
            cmd += f",{normalize_source(destination)}"
        self._write(cmd)

    def pwd(self) -> str:
        return unquote_string(self._query(":DISK:PWD?"))

    def cd(self, directory: str) -> None:
        self._write(f":DISK:CDIRectory {quote_string(directory)}")

    def mkdir(self, directory: str) -> None:
        self._write(f":DISK:MDIRectory {quote_string(directory)}")

    def delete(self, filename: str) -> None:
        self._write(f":DISK:DELete {quote_string(filename)}")


class System(Node):
    header = bool_setting(":SYSTem:HEADer", "Prefix query answers with headers (the driver needs OFF).")
    longform = bool_setting(":SYSTem:LONGform", "Long-form keywords in answers.")
    date = string_setting(":SYSTem:DATE", "Date as the scope reports it.", readonly=True)
    time = string_setting(":SYSTem:TIME", "Time as the scope reports it.", readonly=True)

    def preset(self, factory: bool = False) -> None:
        """Default Setup (``factory=True`` also resets preferences, memories, skews)."""
        self._write(":SYSTem:PRESet " + ("FACTory" if factory else "DEFault"))

    def errors(self) -> list[tuple[int, str]]:
        """Drain and return the error queue."""
        return self._scope.read_errors()

    def get_setup(self) -> bytes:
        """Complete instrument setup as an opaque binary blob."""
        return self._scope.query_block(":SYSTem:SETup?")

    def set_setup(self, blob: bytes) -> None:
        """Restore a blob from :meth:`get_setup`."""
        self._scope.write_block(":SYSTem:SETup", blob)
