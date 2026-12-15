"""Behavioural MSOS804A model for running the driver without hardware.

Not a firmware emulator. Channels (t = 0 at trigger):
    CHAN1  VBUS hot-plug, 5 V * (1 - exp(-t/20us))
    CHAN2  inrush current into 10 uF plus a 0.1 A load
    CHAN3  1 MHz sine, 1 V amplitude
    CHAN4  10 kHz square, 0..3.3 V
    POD1/2 8-bit counter
"""

from __future__ import annotations

import json
import math
import re
import struct
import zlib
from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np

from .. import commands
from ..errors import ProtocolError
from ..ieee488 import (
    block_header_length,
    encode_block,
    parse_csv,
    quote_string,
    split_commands,
    unquote_string,
)

IDN = "KEYSIGHT TECHNOLOGIES,MSOS804A,SIM0000001,06.72.00000"
INVALID = "9.99999E+37"
VBUS = 5.0
TAU = 20e-6
CAP = 10e-6
LOAD_A = 0.1

# Default values (as the scope would answer, header OFF, short form).
_DEFAULTS: dict[str, str] = {
    ":CHANnel<N>:DISPlay": "0",
    ":CHANnel<N>:SCALe": "1.00000E-01",
    ":CHANnel<N>:OFFSet": "0.00000E+00",
    ":CHANnel<N>:INPut": "DC",
    ":CHANnel<N>:INVert": "0",
    ":CHANnel<N>:LABel": '""',
    ":CHANnel<N>:UNITs": "VOLT",
    ":CHANnel<N>:BWLimit": "0",
    ":CHANnel<N>:PROBe": "1.00000E+00,RAT",
    ":CHANnel<N>:PROBe:ID": '"No Probe"',
    ":CHANnel<N>:PROBe:SKEW": "0.00000E+00",
    ":CHANnel<N>:PROBe:EXTernal": "0",
    ":CHANnel<N>:PROBe:EXTernal:GAIN": "1.00000E+00,RAT",
    ":CHANnel<N>:PROBe:EXTernal:UNITs": "VOLT",
    ":CHANnel<N>:PROBe:EXTernal:OFFSet": "0.00000E+00",
    ":DIGital<N>:DISPlay": "0",
    ":DIGital<N>:LABel": '""',
    ":DIGital<N>:THReshold": "1.40000E+00",
    ":POD<N>:DISPlay": "0",
    ":POD<N>:THReshold": "1.40000E+00",
    ":TIMebase:SCALe": "1.00000E-05",
    ":TIMebase:POSition": "0.00000E+00",
    ":TIMebase:REFerence": "CENT",
    ":TIMebase:REFerence:PERCent": "50",
    ":TIMebase:ROLL:ENABle": "0",
    ":TRIGger:MODE": "EDGE",
    ":TRIGger:SWEep": "AUTO",
    ":TRIGger:HOLDoff": "1.00000E-07",
    ":TRIGger:HOLDoff:MODE": "FIX",
    ":TRIGger:EDGE:SOURce": "CHAN1",
    ":TRIGger:EDGE:SLOPe": "POS",
    ":TRIGger:EDGE:COUPling": "DC",
    ":TRIGger:GLITch:POLarity": "POS",
    ":TRIGger:GLITch:SOURce": "CHAN1",
    ":TRIGger:GLITch:WIDTh": "1.00000E-09",
    ":TRIGger:PWIDth:DIRection": "GTH",
    ":TRIGger:PWIDth:POLarity": "POS",
    ":TRIGger:PWIDth:SOURce": "CHAN1",
    ":TRIGger:PWIDth:TPOint": "EPUL",
    ":TRIGger:PWIDth:WIDTh": "1.00000E-09",
    ":TRIGger:AND:ENABle": "0",
    ":ACQuire:MODE": "RTIM",
    ":ACQuire:SRATe[:ANALog]": "2.00000E+10",
    ":ACQuire:SRATe[:ANALog]:AUTO": "1",
    ":ACQuire:SRATe:DIGital": "1.60000E+10",
    ":ACQuire:SRATe:DIGital:AUTO": "1",
    ":ACQuire:POINts[:ANALog]": "10000",
    ":ACQuire:POINts:AUTO": "1",
    ":ACQuire:AVERage": "0",
    ":ACQuire[:AVERage]:COUNt": "16",
    ":ACQuire:BANDwidth": "8.00000E+09",
    ":ACQuire:INTerpolate": "1",
    ":ACQuire:HRESolution": "AUTO",
    ":ACQuire:COMPlete": "90",
    ":ACQuire:SEGMented:COUNt": "2",
    ":ACQuire:POINts:DIGital": "10000",
    ":WAVeform:FORMat": "ASC",
    ":WAVeform:BYTeorder": "MSBF",
    ":WAVeform:STReaming": "0",
    ":WAVeform:VIEW": "ALL",
    ":WAVeform:SOURce": "CHAN1",
    ":WAVeform:SEGMented:ALL": "0",
    ":MEASure:STATistics": "ON",
    ":MEASure:SENDvalid": "0",
    ":MEASure:SOURce": "CHAN1",
    ":SYSTem:HEADer": "1",
    ":SYSTem:LONGform": "0",
    ":DISPlay:LABel": "0",
    ":ANALyze:AEDGes": "0",
    ":FUNCtion<N>:DISPlay": "0",
    ":WMEMory<N>:DISPlay": "0",
    "*ESE": "0",
    "*SRE": "0",
    ":MARKer<N>:ENABle": "0",
    ":MARKer<N>:NAME": '""',
    ":MARKer<N>:TYPE": "XMAN",
    ":MARKer<N>:SOURce": "CHAN1",
    ":MARKer<N>:X:POSition": "0.00000E+00",
    ":MARKer<N>:Y:POSition": "0.00000E+00",
}
_PERSISTENT_ON_RESET = {":SYSTem:HEADer", ":SYSTem:LONGform"}


@dataclass
class _Error:
    code: int
    msg: str


@dataclass
class SimulatedInfiniium:
    """Stateful fake instrument. Feed it program messages with :meth:`process`."""

    idn: str = IDN
    #: When False, :SINGle never completes (models a missing trigger).
    trigger_ready: bool = True
    #: Seed for the added noise (deterministic captures).
    seed: int = 1234
    #: Cap on simulated record length so tests stay fast.
    max_points: int = 2_000_000
    settings: dict[tuple[str, tuple[int, ...]], str] = field(default_factory=dict)
    errors: list[_Error] = field(default_factory=list)
    log: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.run_state = "RUN"
        self._pder = False
        self._ader = False
        self._captures = 0
        self._functions: dict[int, tuple[str, list[str]]] = {}
        self._installed: list[tuple[str, list[str]]] = []
        self._disk_files: dict[str, str] = {}
        self._pwd = "C:\\Users\\Public\\Documents\\Infiniium"
        # a scope powers up with channel 1 on
        self.settings[(":CHANnel<N>:DISPlay", (1,))] = "1"

    def get(self, pattern: str, idx: tuple[int, ...] = ()) -> str:
        return self.settings.get((pattern, idx), _DEFAULTS.get(pattern, "0"))

    def set(self, pattern: str, idx: tuple[int, ...], value: str) -> None:
        self.settings[(pattern, idx)] = value

    def getf(self, pattern: str, idx: tuple[int, ...] = ()) -> float:
        return float(parse_csv(self.get(pattern, idx))[0])

    def push_error(self, code: int, msg: str) -> None:
        if len(self.errors) >= 30:
            self.errors[-1] = _Error(-350, "Queue overflow")
            return
        self.errors.append(_Error(code, msg))

    def process(self, message: bytes) -> list[bytes]:
        """Execute one program message (without terminator); return responses in order."""
        message = message.rstrip(b"\r\n")
        responses: list[bytes] = []
        # only :SYSTem:SETup takes a block argument
        hash_pos = message.find(b" #")
        if hash_pos > 0 and commands.lookup(message[:hash_pos].decode("ascii", "replace")) is not None:
            header = message[:hash_pos].decode("ascii")
            try:
                hl, n = block_header_length(message[hash_pos + 1 :])
                blob = message[hash_pos + 1 + hl : hash_pos + 1 + hl + n] if n >= 0 else message[hash_pos + 3 :]
            except ProtocolError:
                self.push_error(-160, "Block data error")
                return responses
            self.log.append(f"{header} <{len(blob)} bytes>")
            self._block_command(header, blob)
            return responses
        text = message.decode("ascii", "replace")
        for cmd in split_commands(text):
            self.log.append(cmd)
            r = self._execute(cmd)
            if r is not None:
                responses.append(r)
        return responses

    def _execute(self, cmd: str) -> bytes | None:
        parts = cmd.split(None, 1)
        header = parts[0]
        arg = parts[1].strip() if len(parts) > 1 else ""
        is_query = header.endswith("?")
        entry = commands.lookup(header)
        if entry is None or (is_query and not entry.query) or (not is_query and not entry.command):
            self.push_error(-113, "Undefined header")
            return None
        idx = tuple(int(x) for x in re.findall(r"[A-Za-z](\d+)", header.rstrip("?")))
        handler = _HANDLERS.get(entry.pattern)
        if handler is not None:
            out = handler(self, idx, arg, is_query)
        elif is_query:
            out = self.get(entry.pattern, idx)
        else:
            if not arg:
                self.push_error(-109, "Missing parameter")
                return None
            self._store(entry.pattern, idx, arg)
            out = None
        if not is_query:
            return None
        if out is None:
            return None
        return out if isinstance(out, bytes) else str(out).encode("ascii")

    def _store(self, pattern: str, idx: tuple[int, ...], arg: str) -> None:
        default = _DEFAULTS.get(pattern)
        if default is not None:
            first_default = parse_csv(default)[0]
            first_arg = parse_csv(arg)[0]
            if _is_number(first_default) and not _is_number(first_arg) and not _is_keyword(first_arg):
                self.push_error(-104, "Data type error")
                return None
            is_bool_setting = default in ("0", "1") and pattern != ":CHANnel<N>:BWLimit"
            if is_bool_setting and first_arg.upper() not in ("0", "1", "ON", "OFF") and not _is_number(first_arg):
                self.push_error(-224, "Illegal parameter value")
                return None
            if first_arg.upper() in ("ON", "OFF") and default in ("0", "1"):
                arg = "1" if first_arg.upper() == "ON" else "0"
        if _is_number(arg):
            arg = _nr3(float(arg)) if "." in arg or "E" in arg.upper() else arg
        self.set(pattern, idx, arg)
        return None

    def _block_command(self, header: str, blob: bytes) -> None:
        entry = commands.lookup(header)
        if entry is None or entry.pattern != ":SYSTem:SETup":
            self.push_error(-113, "Undefined header")
            return
        try:
            data = json.loads(blob.decode("utf-8"))
        except ValueError:
            self.push_error(-222, "Data out of range")
            return
        try:
            self.settings = {(str(p), tuple(int(i) for i in idx)): str(v) for p, idx, v in data}
        except (TypeError, ValueError):
            self.push_error(-222, "Data out of range")

    def _capture(self) -> None:
        self._captures += 1
        self.run_state = "STOP"
        self._pder = self._ader = True

    def timebase(self) -> tuple[float, float, int]:
        """Return (x_origin, x_increment, points) of the current record."""
        scale = self.getf(":TIMebase:SCALe")
        rng = 10.0 * scale
        ref = self.get(":TIMebase:REFerence").upper()
        frac = {"LEFT": 0.0, "CENT": 0.5, "CENTER": 0.5, "RIGH": 1.0, "RIGHT": 1.0}.get(ref)
        if frac is None:
            frac = self.getf(":TIMebase:REFerence:PERCent") / 100.0
        pos = self.getf(":TIMebase:POSition")
        if self.get(":ACQuire:POINts:AUTO") == "1" and self.get(":ACQuire:SRATe[:ANALog]:AUTO") == "1":
            points = int(self.getf(":ACQuire:POINts[:ANALog]"))
        elif self.get(":ACQuire:SRATe[:ANALog]:AUTO") == "0":
            points = round(rng * self.getf(":ACQuire:SRATe[:ANALog]"))
        else:
            points = int(self.getf(":ACQuire:POINts[:ANALog]"))
        points = max(16, min(points, self.max_points))
        return pos - frac * rng, rng / points, points

    def signal(self, source: str, t: np.ndarray) -> tuple[np.ndarray, str]:
        rng = np.random.default_rng(self.seed + self._captures + zlib.crc32(source.encode()) % 1000)
        s = source.upper()
        if s == "CHAN1":
            v = np.where(t < 0, 0.0, VBUS * (1 - np.exp(-np.clip(t, 0, None) / TAU)))
            return v + rng.normal(0, 2e-3, t.size), "V"
        if s == "CHAN2":
            i = np.where(t < 0, 0.0, CAP * VBUS / TAU * np.exp(-np.clip(t, 0, None) / TAU) + LOAD_A)
            return i + rng.normal(0, 2e-3, t.size), "A"
        if s == "CHAN3":
            return np.sin(2 * np.pi * 1e6 * t) + rng.normal(0, 1e-3, t.size), "V"
        if s == "CHAN4":
            return np.where((t * 1e4) % 1.0 < 0.5, 3.3, 0.0) + rng.normal(0, 1e-3, t.size), "V"
        m = re.match(r"FUNC(\d+)$", s)
        if m and int(m.group(1)) in self._functions:
            op, operands = self._functions[int(m.group(1))]
            vals = [self.signal(o, t)[0] if not _is_number(o) else np.full(t.size, float(o)) for o in operands]
            dt = t[1] - t[0] if t.size > 1 else 1.0
            ops: dict[str, Callable[[], np.ndarray]] = {
                "ADD": lambda: vals[0] + vals[1],
                "SUBT": lambda: vals[0] - vals[1],
                "MULT": lambda: vals[0] * vals[1],
                "DIV": lambda: vals[0] / np.where(vals[1] == 0, np.nan, vals[1]),
                "INT": lambda: np.cumsum(vals[0]) * dt,
                "DIFF": lambda: np.gradient(vals[0], dt),
                "ABS": lambda: np.abs(vals[0]),
                "INV": lambda: -vals[0],
                "AVER": lambda: vals[0],
                "FFTM": lambda: np.abs(np.fft.rfft(vals[0]))[: t.size].repeat(2)[: t.size],
            }
            return ops.get(op, lambda: vals[0])(), "V"
        if s.startswith("WMEM"):
            return np.zeros(t.size), "V"
        raise KeyError(source)

    def record(self, source: str) -> tuple[np.ndarray, np.ndarray, str, float, float]:
        """(t, values, units, y_increment, y_origin) for a source."""
        x0, dx, n = self.timebase()
        t = x0 + np.arange(n) * dx
        v, units = self.signal(source, t)
        m = re.match(r"CHAN(\d)$", source.upper())
        if m:
            scale = self.getf(":CHANnel<N>:SCALe", (int(m.group(1)),))
            offset = self.getf(":CHANnel<N>:OFFSet", (int(m.group(1)),))
            if self.get(":CHANnel<N>:INVert", (int(m.group(1)),)) == "1":
                v = -v
            lo, hi = offset - 4 * scale, offset + 4 * scale
            v = np.clip(v, lo - scale, hi + scale)  # ADC overrange ~1 div
            yinc = (10 * scale) / 65000.0  # WORD codes span the +/-5 div the ADC can see
            return t, v, units, yinc, offset
        span = float(np.nanmax(np.abs(v))) if v.size else 1.0
        yinc = max(span, 1e-12) / 30000.0
        return t, v, units, yinc, 0.0

    def measure(self, name: str, args: list[str]) -> float:
        src = next((a.upper() for a in args if re.match(r"(CHAN|FUNC|WMEM)\d+$", a.upper())), None)
        src = src or self.get(":MEASure:SOURce").upper()
        try:
            t, v, *_ = self.record(src)
        except KeyError:
            return float(INVALID)
        v = np.asarray(v, dtype=float)
        top, base = float(np.percentile(v, 99)), float(np.percentile(v, 1))
        mid = (top + base) / 2
        rising, falling = _crossings(v, mid - 0.1 * (top - base), mid + 0.1 * (top - base))
        dt = float(t[1] - t[0])

        def edge_time(lvl_lo: float, lvl_hi: float, up: bool) -> float:
            idx = (
                np.flatnonzero((v[:-1] < lvl_lo) & (v[1:] >= lvl_lo))
                if up
                else np.flatnonzero((v[:-1] > lvl_hi) & (v[1:] <= lvl_hi))
            )
            if idx.size == 0:
                return float(INVALID)
            i0 = idx[0]
            target = lvl_hi if up else lvl_lo
            after = np.flatnonzero((v[i0:] >= target) if up else (v[i0:] <= target))
            return float(after[0] * dt) if after.size else float(INVALID)

        amp = top - base
        n = name.upper()
        if n == "VMAX":
            return float(v.max())
        if n == "VMIN":
            return float(v.min())
        if n == "VPP":
            return float(v.max() - v.min())
        if n == "VTOP":
            return top
        if n == "VBAS":
            return base
        if n == "VAMP":
            return amp
        if n == "VAV":
            return float(v.mean())
        if n == "VRMS":
            ac = any(a.upper() == "AC" for a in args)
            return float(np.sqrt(np.mean((v - v.mean()) ** 2))) if ac else float(np.sqrt(np.mean(v**2)))
        if n == "AREA":
            return float(np.sum((v[1:] + v[:-1]) * 0.5 * np.diff(t)))
        if n in ("PER", "FREQ"):
            if rising.size < 2:
                return float(INVALID)
            per = float(np.mean(np.diff(rising)) * dt)
            return per if n == "PER" else 1.0 / per
        if n == "DUTY":
            return float(np.mean(v > mid) * 100) if rising.size and falling.size else float(INVALID)
        if n == "RIS":
            return edge_time(base + 0.1 * amp, base + 0.9 * amp, True)
        if n == "FALL":
            return edge_time(base + 0.1 * amp, base + 0.9 * amp, False)
        if n in ("PWID", "NWID"):
            if rising.size == 0 or falling.size == 0:
                return float(INVALID)
            if n == "PWID":
                f = falling[falling > rising[0]]
                return float((f[0] - rising[0]) * dt) if f.size else float(INVALID)
            r = rising[rising > falling[0]]
            return float((r[0] - falling[0]) * dt) if r.size else float(INVALID)
        if n == "OVER":
            return float((v.max() - top) / amp * 100) if amp > 0 else float(INVALID)
        if n == "PRES":
            return float((base - v.min()) / amp * 100) if amp > 0 else float(INVALID)
        if n == "VTIM":
            try:
                ts = float(args[0])
            except (IndexError, ValueError):
                return float(INVALID)
            return float(np.interp(ts, t, v))
        return float(INVALID)


def _crossings(v: np.ndarray, lo: float, hi: float) -> tuple[np.ndarray, np.ndarray]:
    """Rising/falling crossing indices with hysteresis (like the scope's measurement engine)."""
    state = np.where(v > hi, 1, np.where(v < lo, 0, -1))
    idx = np.where(state >= 0, np.arange(v.size), 0)
    np.maximum.accumulate(idx, out=idx)
    filled = state[idx]
    filled[: np.argmax(state >= 0)] = -1
    d = np.diff(filled)
    valid = filled[:-1] >= 0
    return np.flatnonzero((d == 1) & valid), np.flatnonzero((d == -1) & valid & (filled[1:] == 0))


def _is_number(s: str) -> bool:
    try:
        float(s)
        return True
    except ValueError:
        return False


def _is_keyword(s: str) -> bool:
    return bool(re.match(r"^[A-Za-z][A-Za-z0-9]*$", s))


def _nr3(v: float) -> str:
    return f"{v:.5E}"


def _png(width: int = 64, height: int = 48) -> bytes:
    """A small valid PNG (grey gradient) standing in for a screenshot."""
    raw = b"".join(b"\x00" + bytes((x * 4) & 0xFF for x in range(width)) for _ in range(height))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


def _short_upper(token: str) -> str:
    m = re.match(r"^([A-Z]+)", token.strip())
    return m.group(1) if m else token.strip().upper()


Handler = Callable[[SimulatedInfiniium, tuple[int, ...], str, bool], "str | bytes | None"]
_HANDLERS: dict[str, Handler] = {}


def handles(*patterns: str) -> Callable[[Handler], Handler]:
    def deco(fn: Handler) -> Handler:
        for p in patterns:
            _HANDLERS[p] = fn
        return fn

    return deco


@handles("*IDN")
def _idn(sim: SimulatedInfiniium, idx: tuple[int, ...], arg: str, q: bool) -> str:
    return sim.idn


@handles("*OPT")
def _opt(sim: SimulatedInfiniium, idx: tuple[int, ...], arg: str, q: bool) -> str:
    return '"SIM"'


@handles("*OPC")
def _opc(sim: SimulatedInfiniium, idx: tuple[int, ...], arg: str, q: bool) -> str | None:
    return "1" if q else None


@handles("*CLS")
def _cls(sim: SimulatedInfiniium, idx: tuple[int, ...], arg: str, q: bool) -> None:
    sim.errors.clear()
    return None


@handles("*RST", ":SYSTem:PRESet")
def _rst(sim: SimulatedInfiniium, idx: tuple[int, ...], arg: str, q: bool) -> None:
    keep = {k: v for k, v in sim.settings.items() if k[0] in _PERSISTENT_ON_RESET}
    sim.settings = keep
    sim.set(":CHANnel<N>:DISPlay", (1,), "1")
    sim._functions.clear()
    sim._installed.clear()
    sim.run_state = "RUN"
    return None


@handles("*TST")
def _tst(sim: SimulatedInfiniium, idx: tuple[int, ...], arg: str, q: bool) -> str:
    return "0"


@handles("*ESR", "*STB")
def _zero(sim: SimulatedInfiniium, idx: tuple[int, ...], arg: str, q: bool) -> str:
    return "0"


@handles("*TRG")
def _trg(sim: SimulatedInfiniium, idx: tuple[int, ...], arg: str, q: bool) -> None:
    if sim.run_state == "SING":
        sim._capture()
    return None


@handles("*WAI", "*SAV", "*RCL", ":CDISplay", ":MEASure:SCRatch")
def _noop(sim: SimulatedInfiniium, idx: tuple[int, ...], arg: str, q: bool) -> None:
    return None


@handles(":SYSTem:ERRor")
def _err(sim: SimulatedInfiniium, idx: tuple[int, ...], arg: str, q: bool) -> str:
    if not sim.errors:
        return '0,"No error"' if arg.upper().startswith("STR") else "0"
    e = sim.errors.pop(0)
    return f"{e.code},{quote_string(e.msg)}" if arg.upper().startswith("STR") else str(e.code)


@handles(":SYSTem:SETup")
def _setup(sim: SimulatedInfiniium, idx: tuple[int, ...], arg: str, q: bool) -> bytes | None:
    if q:
        blob = json.dumps([[k[0], list(k[1]), v] for k, v in sim.settings.items()]).encode()
        return encode_block(blob)
    sim.push_error(-104, "Data type error")
    return None


@handles(":SYSTem:DATE")
def _date(sim: SimulatedInfiniium, idx: tuple[int, ...], arg: str, q: bool) -> str:
    return '"15 DEC 2026"'


@handles(":SYSTem:TIME")
def _time(sim: SimulatedInfiniium, idx: tuple[int, ...], arg: str, q: bool) -> str:
    return '"10:00:00"'


@handles(":MODel")
def _model(sim: SimulatedInfiniium, idx: tuple[int, ...], arg: str, q: bool) -> str:
    return quote_string(sim.idn.split(",")[1])


@handles(":SERial")
def _serial(sim: SimulatedInfiniium, idx: tuple[int, ...], arg: str, q: bool) -> str | None:
    return quote_string(sim.idn.split(",")[2]) if q else None


@handles(":RUN")
def _run(sim: SimulatedInfiniium, idx: tuple[int, ...], arg: str, q: bool) -> None:
    sim.run_state = "RUN"
    return None


@handles(":STOP")
def _stop(sim: SimulatedInfiniium, idx: tuple[int, ...], arg: str, q: bool) -> None:
    sim.run_state = "STOP"
    return None


@handles(":SINGle")
def _single(sim: SimulatedInfiniium, idx: tuple[int, ...], arg: str, q: bool) -> None:
    sim.run_state = "SING"
    if sim.trigger_ready or sim.get(":TRIGger:SWEep").upper().startswith("AUTO"):
        sim._capture()
    return None


@handles(":DIGitize")
def _digitize(sim: SimulatedInfiniium, idx: tuple[int, ...], arg: str, q: bool) -> None:
    for a in parse_csv(arg) if arg else []:
        m = re.match(r"CHAN(?:NEL)?(\d)$", a.upper())
        if m:
            sim.set(":CHANnel<N>:DISPlay", (int(m.group(1)),), "1")
    sim._capture()
    return None


@handles(":RSTate")
def _rstate(sim: SimulatedInfiniium, idx: tuple[int, ...], arg: str, q: bool) -> str:
    return sim.run_state


@handles(":PDER", ":ADER", ":AER", ":TER")
def _ader(sim: SimulatedInfiniium, idx: tuple[int, ...], arg: str, q: bool) -> str:
    val = sim._pder
    sim._pder = False
    sim._ader = False
    return "1" if val else "0"


@handles(":OPERegister")
def _oper(sim: SimulatedInfiniium, idx: tuple[int, ...], arg: str, q: bool) -> str:
    return "0"


@handles(":AUToscale")
def _autoscale(sim: SimulatedInfiniium, idx: tuple[int, ...], arg: str, q: bool) -> None:
    sim.set(":CHANnel<N>:SCALe", (1,), _nr3(1.0))
    sim.set(":CHANnel<N>:OFFSet", (1,), _nr3(2.5))
    sim.set(":TIMebase:SCALe", (), _nr3(20e-6))
    sim.run_state = "RUN"
    return None


def _source_toggle(sim: SimulatedInfiniium, arg: str, on: bool) -> bool:
    a = arg.strip().upper()
    m = re.match(r"(CHAN(?:NEL)?|FUNC(?:TION)?|WMEM(?:ORY)?|DIG(?:ITAL)?|POD)(\d+)$", a)
    if not m:
        sim.push_error(-224, "Illegal parameter value")
        return False
    kind = _short_upper(m.group(1))[:3]
    pattern = {
        "CHA": ":CHANnel<N>:DISPlay",
        "FUN": ":FUNCtion<N>:DISPlay",
        "WME": ":WMEMory<N>:DISPlay",
        "DIG": ":DIGital<N>:DISPlay",
        "POD": ":POD<N>:DISPlay",
    }[kind]
    sim.set(pattern, (int(m.group(2)),), "1" if on else "0")
    return True


@handles(":VIEW")
def _view(sim: SimulatedInfiniium, idx: tuple[int, ...], arg: str, q: bool) -> None:
    _source_toggle(sim, arg, True)
    return None


@handles(":BLANk")
def _blank(sim: SimulatedInfiniium, idx: tuple[int, ...], arg: str, q: bool) -> None:
    _source_toggle(sim, arg, False)
    return None


@handles(":STATus")
def _status(sim: SimulatedInfiniium, idx: tuple[int, ...], arg: str, q: bool) -> str | None:
    a = arg.strip().upper()
    m = re.match(r"(CHAN|FUNC|WMEM|DIG|POD)\w*?(\d+)$", a)
    if not m:
        sim.push_error(-224, "Illegal parameter value")
        return None
    pattern = {
        "CHAN": ":CHANnel<N>:DISPlay",
        "FUNC": ":FUNCtion<N>:DISPlay",
        "WMEM": ":WMEMory<N>:DISPlay",
        "DIG": ":DIGital<N>:DISPlay",
        "POD": ":POD<N>:DISPlay",
    }[m.group(1)]
    return sim.get(pattern, (int(m.group(2)),))


@handles(":ENABle", ":DISable")
def _enable(sim: SimulatedInfiniium, idx: tuple[int, ...], arg: str, q: bool) -> None:
    if not arg.upper().startswith("DIG"):
        sim.push_error(-224, "Illegal parameter value")
        return None
    on = sim.log[-1].upper().startswith(":ENAB")
    for i in range(16):
        sim.set(":DIGital<N>:DISPlay", (i,), "1" if on else "0")
    return None


@handles(":TRIGger:LEVel")
def _trig_level(sim: SimulatedInfiniium, idx: tuple[int, ...], arg: str, q: bool) -> str | None:
    f = parse_csv(arg)
    src = re.sub(r"^CHANNEL", "CHAN", f[0].strip().upper()) if f and f[0] else ""
    src = "AUX" if src.startswith("AUX") else src
    if not re.match(r"^(CHAN\d|AUX)$", src):
        sim.push_error(-224, "Illegal parameter value")
        return None
    if q:
        return sim.settings.get((":TRIGger:LEVel|" + src, ()), _nr3(0.0))
    if len(f) < 2 or not _is_number(f[1]):
        sim.push_error(-109, "Missing parameter")
        return None
    sim.settings[(":TRIGger:LEVel|" + src, ())] = _nr3(float(f[1]))
    return None


@handles(":TRIGger:EDGE:SOURce")
def _edge_src(sim: SimulatedInfiniium, idx: tuple[int, ...], arg: str, q: bool) -> str | None:
    if q:
        return sim.get(":TRIGger:EDGE:SOURce")
    a = arg.upper()
    m = re.match(r"^(CHAN(?:NEL)?([1-4])|DIG(?:ITAL)?(\d+)|AUX|LINE)$", a)
    if not m or (m.group(3) and int(m.group(3)) > 15):
        sim.push_error(-224, "Illegal parameter value")
        return None
    short = f"CHAN{m.group(2)}" if m.group(2) else (f"DIG{m.group(3)}" if m.group(3) else a)
    sim.set(":TRIGger:EDGE:SOURce", (), short)
    return None


@handles(":TIMebase:REFerence:PERCent")
def _tb_ref_pct(sim: SimulatedInfiniium, idx: tuple[int, ...], arg: str, q: bool) -> str | None:
    if q:
        return sim.get(":TIMebase:REFerence:PERCent")
    if not _is_number(arg) or not 0 <= float(arg) <= 100:
        sim.push_error(-222, "Data out of range")
        return None
    sim.set(":TIMebase:REFerence:PERCent", (), str(int(float(arg))))
    sim.set(":TIMebase:REFerence", (), "PERC")  # a custom reference point replaces LEFT/CENTER/RIGHT
    return None


@handles(":TIMebase:RANGe")
def _tb_range(sim: SimulatedInfiniium, idx: tuple[int, ...], arg: str, q: bool) -> str | None:
    if q:
        return _nr3(sim.getf(":TIMebase:SCALe") * 10)
    sim.set(":TIMebase:SCALe", (), _nr3(float(arg) / 10))
    return None


@handles(":CHANnel<N>:RANGe")
def _ch_range(sim: SimulatedInfiniium, idx: tuple[int, ...], arg: str, q: bool) -> str | None:
    if q:
        return _nr3(sim.getf(":CHANnel<N>:SCALe", idx) * 8)
    sim.set(":CHANnel<N>:SCALe", idx, _nr3(float(arg) / 8))
    return None


@handles(":CHANnel<N>:SCALe")
def _ch_scale(sim: SimulatedInfiniium, idx: tuple[int, ...], arg: str, q: bool) -> str | None:
    if q:
        return sim.get(":CHANnel<N>:SCALe", idx)
    if not _is_number(arg) or float(arg) <= 0:
        sim.push_error(-224, "Illegal parameter value")
        return None
    sim.set(":CHANnel<N>:SCALe", idx, _nr3(float(arg)))
    return None


@handles(":CHANnel<N>:INPut")
def _ch_input(sim: SimulatedInfiniium, idx: tuple[int, ...], arg: str, q: bool) -> str | None:
    if q:
        return sim.get(":CHANnel<N>:INPut", idx)
    a = arg.upper()
    norm = {"DC": "DC", "DC50": "DC50", "DCFIFTY": "DC50", "DCF": "DC50", "AC": "AC", "LFR1": "LFR1", "LFR2": "LFR2"}
    if a not in norm:
        sim.push_error(-224, "Illegal parameter value")
        return None
    sim.set(":CHANnel<N>:INPut", idx, norm[a])
    return None


@handles(":CHANnel<N>:BWLimit")
def _ch_bw(sim: SimulatedInfiniium, idx: tuple[int, ...], arg: str, q: bool) -> str | None:
    if q:
        return sim.get(":CHANnel<N>:BWLimit", idx)
    a = arg.upper()
    if a in ("OFF", "0"):
        sim.set(":CHANnel<N>:BWLimit", idx, "0")
    elif _is_number(a) and float(a) in (20e6, 200e6):
        sim.set(":CHANnel<N>:BWLimit", idx, _nr3(float(a)))
    else:
        sim.push_error(-224, "Illegal parameter value")
    return None


@handles(":CHANnel<N>:PROBe")
def _ch_probe(sim: SimulatedInfiniium, idx: tuple[int, ...], arg: str, q: bool) -> str | None:
    if q:
        return sim.get(":CHANnel<N>:PROBe", idx)
    f = parse_csv(arg)
    if not f or not _is_number(f[0]):
        sim.push_error(-104, "Data type error")
        return None
    unit = "DEC" if len(f) > 1 and f[1].upper().startswith("DEC") else "RAT"
    sim.set(":CHANnel<N>:PROBe", idx, f"{_nr3(float(f[0]))},{unit}")
    return None


@handles(":CHANnel<N>:PROBe:AUTozero")
def _autozero(sim: SimulatedInfiniium, idx: tuple[int, ...], arg: str, q: bool) -> None:
    return None


@handles(":ACQuire:SRATe[:ANALog]")
def _srate(sim: SimulatedInfiniium, idx: tuple[int, ...], arg: str, q: bool) -> str | None:
    if q:
        return sim.get(":ACQuire:SRATe[:ANALog]")
    a = arg.upper()
    if a in ("AUTO",):
        sim.set(":ACQuire:SRATe[:ANALog]:AUTO", (), "1")
        return None
    if a == "MAX":
        a = "2E10"
    if not _is_number(a) or not 0 < float(a) <= 20e9:
        sim.push_error(-222, "Data out of range")
        return None
    sim.set(":ACQuire:SRATe[:ANALog]", (), _nr3(float(a)))
    sim.set(":ACQuire:SRATe[:ANALog]:AUTO", (), "0")
    return None


@handles(":ACQuire:POINts[:ANALog]")
def _points(sim: SimulatedInfiniium, idx: tuple[int, ...], arg: str, q: bool) -> str | None:
    if q:
        return str(sim.timebase()[2])
    a = arg.upper()
    if a == "AUTO":
        sim.set(":ACQuire:POINts:AUTO", (), "1")
        return None
    if not _is_number(a) or float(a) < 16:
        sim.push_error(-222, "Data out of range")
        return None
    sim.set(":ACQuire:POINts[:ANALog]", (), str(int(float(a))))
    sim.set(":ACQuire:POINts:AUTO", (), "0")
    return None


@handles(":WAVeform:SOURce")
def _wf_source(sim: SimulatedInfiniium, idx: tuple[int, ...], arg: str, q: bool) -> str | None:
    if q:
        return sim.get(":WAVeform:SOURce")
    a = arg.upper()
    m = re.match(r"^(CHAN(?:NEL)?|FUNC(?:TION)?|WMEM(?:ORY)?|POD)(\d+)$|^PODALL$", a)
    if not m:
        sim.push_error(-224, "Illegal parameter value")
        return None
    short = "PODALL" if a == "PODALL" else _short_upper(m.group(1))[:4] + m.group(2)
    if short.startswith("FUNC") and int(m.group(2)) not in sim._functions:
        sim.push_error(-221, "Settings conflict; function not defined")
        return None
    sim.set(":WAVeform:SOURce", (), short)
    return None


def _preamble(sim: SimulatedInfiniium) -> str:
    src = sim.get(":WAVeform:SOURce")
    x0, dx, n = sim.timebase()
    fmt = {"ASC": 0, "ASCII": 0, "BYTE": 1, "WORD": 2, "BIN": 2, "BINARY": 2}.get(
        sim.get(":WAVeform:FORMat").upper(), 0
    )
    if src.startswith("POD"):
        units, yinc, yorg, wtype = "V", 1.0, 0.0, 1
        n_pts = n
    else:
        _, _, u, yinc, yorg = sim.record(src)
        units, wtype, n_pts = u, 1, n
    if fmt == 1:  # BYTE codes are WORD codes / 256
        yinc *= 256
    ucode = {"V": 1, "A": 4}.get(units, 0)
    return ",".join(
        [
            str(fmt),
            str(wtype),
            str(n_pts),
            "1",
            _nr3(dx),
            _nr3(x0),
            "0",
            _nr3(yinc),
            _nr3(yorg),
            "0",
            "1",
            _nr3(dx * n),
            _nr3(x0),
            _nr3(yinc * 60000),
            _nr3(yorg),
            '"15 DEC 2026"',
            '"10:00:00:00"',
            '"MSOS804A:SIM0000001"',
            "0",
            "100",
            "2",
            str(ucode),
            _nr3(8e9),
            _nr3(0.0),
        ]
    )


@handles(":WAVeform:PREamble")
def _wf_pre(sim: SimulatedInfiniium, idx: tuple[int, ...], arg: str, q: bool) -> str:
    return _preamble(sim)


@handles(":WAVeform:POINts")
def _wf_points(sim: SimulatedInfiniium, idx: tuple[int, ...], arg: str, q: bool) -> str:
    return str(sim.timebase()[2])


@handles(":WAVeform:TYPE")
def _wf_type(sim: SimulatedInfiniium, idx: tuple[int, ...], arg: str, q: bool) -> str:
    return "DIGITAL" if sim.get(":WAVeform:SOURce").startswith("POD") else "RAW"


@handles(
    ":WAVeform:XINCrement",
    ":WAVeform:XORigin",
    ":WAVeform:YINCrement",
    ":WAVeform:YORigin",
    ":WAVeform:XUNits",
    ":WAVeform:YUNits",
    ":WAVeform:COUNt",
    ":WAVeform:COMPlete",
    ":WAVeform:COUPling",
)
def _wf_scalar(sim: SimulatedInfiniium, idx: tuple[int, ...], arg: str, q: bool) -> str:
    f = parse_csv(_preamble(sim))
    which = sim.log[-1].upper()
    for key, pos in (("XINC", 4), ("XOR", 5), ("YINC", 7), ("YOR", 8), ("COUN", 3), ("COMP", 19), ("COUP", 10)):
        if key in which:
            return f[pos]
    return "VOLT" if "YUN" in which else "SECOND"


@handles(":WAVeform:DATA")
def _wf_data(sim: SimulatedInfiniium, idx: tuple[int, ...], arg: str, q: bool) -> bytes | None:
    if sim._captures == 0:
        sim.push_error(-230, "Data corrupt or stale; no acquisition")
        return encode_block(b"")
    src = sim.get(":WAVeform:SOURce")
    fmt = sim.get(":WAVeform:FORMat").upper()
    order = "<" if sim.get(":WAVeform:BYTeorder").upper().startswith("LSB") else ">"
    if src.startswith("POD"):
        _, _, n = sim.timebase()
        codes: np.ndarray = (np.arange(n) // 16 % 256).astype(np.int64)
        if src == "POD2":
            codes = 255 - codes
        if src == "PODALL":
            codes = codes | ((255 - codes) << 8)
        vals = codes.astype(np.float64)
        yinc, yorg = 1.0, 0.0
    else:
        _, vals, _, yinc, yorg = sim.record(src)
    n = vals.size
    start, size = 1, n
    if arg:
        f = parse_csv(arg)
        start = int(float(f[0]))
        size = int(float(f[1])) if len(f) > 1 else n - start + 1
        if start < 1 or start > n:
            sim.push_error(-222, "Data out of range")
            return encode_block(b"")
        size = max(0, min(size, n - start + 1))
    sl = slice(start - 1, start - 1 + size)
    if fmt.startswith("ASC"):
        return (",".join(f"{v:.6E}" for v in vals[sl]) + ",").encode("ascii")
    codes = np.clip(np.round((vals[sl] - yorg) / yinc), -32767, 32767)
    if fmt.startswith("BYTE"):
        codes = np.clip(np.round(codes / 256), -127, 127)
        return encode_block(codes.astype("i1").tobytes())
    return encode_block(codes.astype(order + "i2").tobytes())


@handles(":DISPlay:DATA")
def _disp_data(sim: SimulatedInfiniium, idx: tuple[int, ...], arg: str, q: bool) -> bytes:
    return encode_block(_png())


@handles(":DISK:SAVE:WAVeform", ":DISK:SAVE:SETup", ":DISK:SAVE:IMAGe")
def _disk_save(sim: SimulatedInfiniium, idx: tuple[int, ...], arg: str, q: bool) -> None:
    f = parse_csv(arg)
    name = next((unquote_string(x) for x in f if x.startswith('"')), None)
    if not name:
        sim.push_error(-109, "Missing parameter")
        return None
    sim._disk_files[name] = sim.log[-1]
    return None


@handles(":DISK:LOAD", ":DISK:DELete")
def _disk_load(sim: SimulatedInfiniium, idx: tuple[int, ...], arg: str, q: bool) -> None:
    name = unquote_string(parse_csv(arg)[0]) if arg else ""
    if name not in sim._disk_files:
        sim.push_error(-256, "File name not found")
    elif sim.log[-1].upper().startswith(":DISK:DEL"):
        del sim._disk_files[name]
    return None


@handles(":DISK:PWD")
def _pwd(sim: SimulatedInfiniium, idx: tuple[int, ...], arg: str, q: bool) -> str:
    return quote_string(sim._pwd)


@handles(":DISK:CDIRectory", ":DISK:MDIRectory")
def _cd(sim: SimulatedInfiniium, idx: tuple[int, ...], arg: str, q: bool) -> None:
    if sim.log[-1].upper().startswith(":DISK:CDIR"):
        sim._pwd = unquote_string(arg)
    return None


@handles(":DISK:DIRectory")
def _dir(sim: SimulatedInfiniium, idx: tuple[int, ...], arg: str, q: bool) -> str:
    return str(len(sim._disk_files))


# functions
def _func_op(op: str) -> Handler:
    def h(sim: SimulatedInfiniium, idx: tuple[int, ...], arg: str, q: bool) -> None:
        ops = [a.strip().upper() for a in parse_csv(arg)]
        norm: list[str] = []
        for o in ops:
            m = re.match(r"^(CHAN(?:NEL)?|FUNC(?:TION)?|WMEM(?:ORY)?)(\d+)$", o)
            if m:
                norm.append(_short_upper(m.group(1))[:4] + m.group(2))
            elif _is_number(o):
                norm.append(o)
            else:
                sim.push_error(-224, "Illegal parameter value")
                return None
        need = 1 if op in ("INT", "DIFF", "ABS", "INV", "AVER", "FFTM") else 2
        if len(norm) < need:
            sim.push_error(-109, "Missing parameter")
            return None
        sim._functions[idx[0]] = (op, norm[:need])
        sim.set(":FUNCtion<N>:DISPlay", idx, "1")
        return None

    return h


for _p, _op in (
    (":FUNCtion<N>:ADD", "ADD"),
    (":FUNCtion<N>:SUBTract", "SUBT"),
    (":FUNCtion<N>:MULTiply", "MULT"),
    (":FUNCtion<N>:DIVide", "DIV"),
    (":FUNCtion<N>:INTegrate", "INT"),
    (":FUNCtion<N>:DIFF", "DIFF"),
    (":FUNCtion<N>:ABSolute", "ABS"),
    (":FUNCtion<N>:INVert", "INV"),
    (":FUNCtion<N>:AVERage", "AVER"),
    (":FUNCtion<N>:FFTMagnitude", "FFTM"),
):
    _HANDLERS[_p] = _func_op(_op)


@handles(":FUNCtion<N>")
def _func_def(sim: SimulatedInfiniium, idx: tuple[int, ...], arg: str, q: bool) -> str:
    # like the MSOS804A: with headers off only the operands come back
    if idx[0] not in sim._functions:
        return f":FUNC{idx[0]}:NONE" if sim.get(":SYSTem:HEADer") == "1" else '"NONE"'
    op, ops = sim._functions[idx[0]]
    if sim.get(":SYSTem:HEADer") == "1":
        return f":FUNC{idx[0]}:{op} {','.join(ops)}"
    return ",".join(ops)


# measurements
def _meas(name: str) -> Handler:
    def h(sim: SimulatedInfiniium, idx: tuple[int, ...], arg: str, q: bool) -> str | None:
        args = [a.strip() for a in parse_csv(arg)] if arg else []
        if not q:
            sim._installed.insert(0, (name, args))
            sim._installed = sim._installed[:20]
            return None
        if sim._captures == 0 and sim.run_state != "RUN":
            return INVALID
        v = sim.measure(name, args)
        txt = INVALID if not math.isfinite(v) or abs(v) >= 9.9e37 else _nr3(v)
        if sim.get(":MEASure:SENDvalid") == "1":
            txt += ",0" if txt != INVALID else ",4"
        return txt

    return h


for _p in (
    ":MEASure:VMAX",
    ":MEASure:VMIN",
    ":MEASure:VPP",
    ":MEASure:VTOP",
    ":MEASure:VBASe",
    ":MEASure:VAMPlitude",
    ":MEASure:VAVerage",
    ":MEASure:VRMS",
    ":MEASure:AREA",
    ":MEASure:FREQuency",
    ":MEASure:PERiod",
    ":MEASure:DUTYcycle",
    ":MEASure:RISetime",
    ":MEASure:FALLtime",
    ":MEASure:PWIDth",
    ":MEASure:NWIDth",
    ":MEASure:OVERshoot",
    ":MEASure:PREShoot",
    ":MEASure:VTIMe",
    ":MEASure:DELTatime",
    ":MEASure:TEDGe",
):
    _HANDLERS[_p] = _meas(_short_upper(_p.split(":")[-1]))


@handles(":MEASure:CLEar")
def _meas_clear(sim: SimulatedInfiniium, idx: tuple[int, ...], arg: str, q: bool) -> None:
    sim._installed.clear()
    return None


@handles(":MEASure:RESults")
def _meas_results(sim: SimulatedInfiniium, idx: tuple[int, ...], arg: str, q: bool) -> str:
    out: list[str] = []
    stats = sim.get(":MEASure:STATistics").upper().startswith("ON")
    for name, args in sim._installed:
        v = sim.measure(name, args)
        txt = INVALID if abs(v) >= 9.9e37 else _nr3(v)
        # MSOS804A answers e.g. 'V p-p(1),1.1E-01,...' with statistics on, values only otherwise
        if not stats:
            out.append(txt)
            continue
        src = next((a.upper() for a in args if re.match(r"(CHAN|FUNC)\d", a.upper())), "CHAN1")
        label = {"VPP": "V p-p", "VMAX": "V max", "VMIN": "V min"}.get(name, name)
        out += [f"{label}({re.sub(r'[A-Z]+', '', src)})", txt, txt, txt, txt, _nr3(0.0), "1.00000E+00"]
    return ",".join(out)


@handles(":MEASure:THResholds:METHod", ":MEASure:THResholds:PERCent", ":MEASure:THResholds:ABSolute")
def _thresh(sim: SimulatedInfiniium, idx: tuple[int, ...], arg: str, q: bool) -> str | None:
    f = parse_csv(arg)
    key = (sim.log[-1].split()[0].rstrip("?").upper(), ())
    src = f[0].upper() if f else ""
    if not re.match(r"^(CHAN\d|FUNC\d+|WMEM\d)$", src):
        sim.push_error(-224, "Illegal parameter value")
        return None
    if q:
        return sim.settings.get((key[0] + "|" + src, ()), "PERC" if "METH" in key[0] else "90,50,10")
    sim.settings[(key[0] + "|" + src, ())] = ",".join(f[1:])
    return None


@handles(":WMEMory<N>:SAVE")
def _wmem_save(sim: SimulatedInfiniium, idx: tuple[int, ...], arg: str, q: bool) -> None:
    sim.set(":WMEMory<N>:DISPlay", idx, "1")
    return None


@handles(":FUNCtion<N>:VERTical")
def _func_vert(sim: SimulatedInfiniium, idx: tuple[int, ...], arg: str, q: bool) -> str | None:
    if q:
        return sim.get(":FUNCtion<N>:VERTical", idx) if (":FUNCtion<N>:VERTical", idx) in sim.settings else "AUTO"
    if arg.upper() not in ("AUTO", "MAN", "MANUAL"):
        sim.push_error(-224, "Illegal parameter value")
        return None
    sim.set(":FUNCtion<N>:VERTical", idx, "MAN" if arg.upper().startswith("MAN") else "AUTO")
    return None


# keyword settings: reject unknown keywords like the scope does
_ENUMS: dict[str, set[str]] = {
    ":TIMebase:REFerence": {"LEFT", "CENT", "CENTER", "RIGH", "RIGHT"},
    ":TRIGger:MODE": {
        "EDGE",
        "GLIT",
        "GLITCH",
        "PATT",
        "PATTERN",
        "STAT",
        "STATE",
        "DEL",
        "DELAY",
        "TIM",
        "TIMEOUT",
        "TV",
        "COMM",
        "RUNT",
        "SEQ",
        "SEQUENCE",
        "SHOL",
        "SHOLD",
        "TRAN",
        "TRANSITION",
        "WIND",
        "WINDOW",
        "PWID",
        "PWIDTH",
        "ADV",
        "ADVANCED",
    },
    ":TRIGger:SWEep": {"AUTO", "TRIG", "TRIGGERED", "SING", "SINGLE"},
    ":TRIGger:EDGE:SLOPe": {"POS", "POSITIVE", "NEG", "NEGATIVE", "EITH", "EITHER"},
    ":ACQuire:MODE": {
        "RTIM",
        "RTIME",
        "ETIM",
        "ETIME",
        "PDET",
        "PDETECT",
        "HRES",
        "HRESOLUTION",
        "SEGM",
        "SEGMENTED",
        "SEGP",
        "SEGPDETECT",
        "SEGH",
        "SEGHRES",
    },
    ":WAVeform:FORMat": {"ASC", "ASCII", "BIN", "BINARY", "BYTE", "WORD", "FLO", "FLOAT"},
    ":WAVeform:BYTeorder": {"MSBF", "MSBFIRST", "LSBF", "LSBFIRST"},
    ":WAVeform:VIEW": {"ALL", "MAIN", "WIND", "WINDOW", "CGR", "CGRADE"},
    ":CHANnel<N>:UNITs": {"VOLT", "AMP", "AMPERE", "WATT", "UNKN", "UNKNOWN"},
    ":MARKer<N>:TYPE": {"XMAN", "XMANUAL", "YMAN", "YMANUAL", "TRAC", "TRACK"},
}
_ENUM_SHORT = {
    "CENTER": "CENT",
    "RIGHT": "RIGH",
    "TRIGGERED": "TRIG",
    "SINGLE": "SING",
    "POSITIVE": "POS",
    "NEGATIVE": "NEG",
    "EITHER": "EITH",
    "RTIME": "RTIM",
    "ETIME": "ETIM",
    "ASCII": "ASC",
    "MSBFIRST": "MSBF",
    "LSBFIRST": "LSBF",
    "WINDOW": "WIND",
    "AMPERE": "AMP",
    "UNKNOWN": "UNKN",
    "GLITCH": "GLIT",
    "PWIDTH": "PWID",
    "HRESOLUTION": "HRES",
    "SEGMENTED": "SEGM",
    "PDETECT": "PDET",
    "XMANUAL": "XMAN",
    "YMANUAL": "YMAN",
    "TRACK": "TRAC",
}


def _enum_handler(pattern: str) -> Handler:
    allowed = _ENUMS[pattern]

    def h(sim: SimulatedInfiniium, idx: tuple[int, ...], arg: str, q: bool) -> str | None:
        if q:
            return sim.get(pattern, idx)
        a = arg.strip().upper()
        if a not in allowed:
            sim.push_error(-224, "Illegal parameter value")
            return None
        sim.set(pattern, idx, _ENUM_SHORT.get(a, a))
        return None

    return h


for _p in _ENUMS:
    _HANDLERS[_p] = _enum_handler(_p)
