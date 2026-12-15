"""Preamble decoding and the Waveform container."""

from __future__ import annotations

import csv
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from .errors import ProtocolError
from .ieee488 import parse_csv, parse_int, parse_number, unquote_string

FORMAT_CODES = {0: "ASCII", 1: "BYTE", 2: "WORD", 3: "LONG", 4: "LONGLONG", 5: "FLOAT"}
TYPE_CODES = {1: "RAW", 2: "AVERAGE", 3: "VHISTOGRAM", 4: "HHISTOGRAM", 6: "INTERPOLATE", 10: "PDETECT"}
MODE_CODES = {0: "RTIME", 1: "ETIME", 3: "PDETECT"}
COUPLING_CODES = {0: "AC", 1: "DC", 2: "DC50", 3: "LFREJECT"}
UNIT_CODES = {0: "UNKNOWN", 1: "V", 2: "s", 3: "CONSTANT", 4: "A", 5: "dB", 6: "Hz"}


@dataclass(frozen=True)
class Preamble:
    """Decoded ``:WAVeform:PREamble?`` (field order from the Programmer's Guide)."""

    format: str
    type: str
    points: int
    count: int
    x_increment: float
    x_origin: float
    x_reference: float
    y_increment: float
    y_origin: float
    y_reference: float
    coupling: str
    x_display_range: float
    x_display_origin: float
    y_display_range: float
    y_display_origin: float
    date: str
    time: str
    frame_model: str
    acquire_mode: str
    completion: int
    x_units: str
    y_units: str
    max_bandwidth: float
    min_bandwidth: float
    segment_count: int | None = None

    @classmethod
    def parse(cls, text: str) -> Preamble:
        f = parse_csv(text)
        if len(f) < 24:
            raise ProtocolError(f"Preamble has {len(f)} fields, expected at least 24: {text[:120]!r}")

        def code(table: dict[int, str], s: str) -> str:
            try:
                n = parse_int(s)
            except ProtocolError:
                return unquote_string(s)
            return table.get(n, str(n))

        return cls(
            format=code(FORMAT_CODES, f[0]),
            type=code(TYPE_CODES, f[1]),
            points=parse_int(f[2]),
            count=parse_int(f[3]),
            x_increment=parse_number(f[4]),
            x_origin=parse_number(f[5]),
            x_reference=parse_number(f[6]),
            y_increment=parse_number(f[7]),
            y_origin=parse_number(f[8]),
            y_reference=parse_number(f[9]),
            coupling=code(COUPLING_CODES, f[10]),
            x_display_range=parse_number(f[11]),
            x_display_origin=parse_number(f[12]),
            y_display_range=parse_number(f[13]),
            y_display_origin=parse_number(f[14]),
            date=unquote_string(f[15]),
            time=unquote_string(f[16]),
            frame_model=unquote_string(f[17]),
            acquire_mode=code(MODE_CODES, f[18]),
            completion=parse_int(f[19]),
            x_units=code(UNIT_CODES, f[20]),
            y_units=code(UNIT_CODES, f[21]),
            max_bandwidth=parse_number(f[22]),
            min_bandwidth=parse_number(f[23]),
            segment_count=parse_int(f[24]) if len(f) > 24 and f[24] else None,
        )


def raw_to_values(raw: np.ndarray, pre: Preamble) -> np.ndarray:
    """Scale integer transfer codes to physical units: ``code * yinc + yorigin``.

    Infiniium marks "hole" (no data) samples with the most negative code (-32768 for WORD,
    -128 for BYTE); those become NaN.
    """
    values = raw.astype(np.float64) * pre.y_increment + pre.y_origin
    if raw.dtype.kind == "i":
        hole = np.iinfo(raw.dtype).min
        values[raw == hole] = np.nan
    return values


def time_axis(n: int, pre: Preamble) -> np.ndarray:
    return pre.x_origin + (np.arange(n, dtype=np.float64) - pre.x_reference) * pre.x_increment


@dataclass
class Waveform:
    """One captured record.

    Attributes:
        source: e.g. ``"CHAN1"``.
        t: sample times in seconds relative to the trigger.
        y: samples in ``preamble.y_units`` (volts, amps, ...). NaN where the scope had no data.
        preamble: transfer metadata.
        raw: the integer codes as transferred (None for ASCII transfers).
    """

    source: str
    t: np.ndarray
    y: np.ndarray
    preamble: Preamble
    raw: np.ndarray | None = field(default=None, repr=False)

    def __len__(self) -> int:
        return int(self.y.size)

    @property
    def dt(self) -> float:
        return self.preamble.x_increment

    @property
    def sample_rate(self) -> float:
        return 1.0 / self.preamble.x_increment

    @property
    def duration(self) -> float:
        return len(self) * self.dt

    @property
    def units(self) -> str:
        return self.preamble.y_units

    def window(self, t_start: float | None = None, t_stop: float | None = None) -> Waveform:
        """Return the part of the record between ``t_start`` and ``t_stop`` (seconds)."""
        mask = np.ones(len(self), dtype=bool)
        if t_start is not None:
            mask &= self.t >= t_start
        if t_stop is not None:
            mask &= self.t <= t_stop
        return Waveform(
            self.source,
            self.t[mask],
            self.y[mask],
            self.preamble,
            None if self.raw is None else self.raw[mask],
        )

    def integral(self) -> float:
        """Trapezoidal integral of y over time (e.g. charge in C for a current waveform)."""
        y = np.nan_to_num(self.y)
        return float(np.sum((y[1:] + y[:-1]) * 0.5) * self.dt) if len(self) > 1 else 0.0

    def cumulative_integral(self) -> np.ndarray:
        y = np.nan_to_num(self.y)
        out: np.ndarray = np.zeros(y.shape, dtype=np.float64)
        if len(self) > 1:
            out[1:] = np.cumsum((y[1:] + y[:-1]) * 0.5) * self.dt
        return out

    def to_csv(self, path: str | Path) -> Path:
        p = Path(path)
        with p.open("w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["time_s", f"{self.source}_{self.units}"])
            w.writerows(zip(self.t.tolist(), self.y.tolist(), strict=True))
        return p

    def save_npz(self, path: str | Path) -> Path:
        p = Path(path)
        meta: dict[str, Any] = {k: v for k, v in asdict(self.preamble).items()}
        np.savez_compressed(p, t=self.t, y=self.y, source=self.source, preamble=np.array([meta], dtype=object))
        return p if p.suffix == ".npz" else p.with_suffix(p.suffix + ".npz")

    @classmethod
    def load_npz(cls, path: str | Path) -> Waveform:
        with np.load(path, allow_pickle=True) as d:
            meta = d["preamble"][0]
            return cls(str(d["source"]), d["t"], d["y"], Preamble(**meta))
