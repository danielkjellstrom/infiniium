"""Source name normalisation (1 -> CHAN1, "channel2" -> CHAN2)."""

from __future__ import annotations

import re

from .errors import ValidationError

_SOURCE_RE = re.compile(
    r"^(?P<kind>CHANNEL|CHAN|FUNCTION|FUNC|WMEMORY|WMEM|DIGITAL|DIG|POD|BUS|DIFF|COMMONMODE|COMM)"
    r"(?P<n>\d+)$"
)
_KIND_SHORT = {
    "CHANNEL": "CHAN",
    "CHAN": "CHAN",
    "FUNCTION": "FUNC",
    "FUNC": "FUNC",
    "WMEMORY": "WMEM",
    "WMEM": "WMEM",
    "DIGITAL": "DIG",
    "DIG": "DIG",
    "POD": "POD",
    "BUS": "BUS",
    "DIFF": "DIFF",
    "COMMONMODE": "COMM",
    "COMM": "COMM",
}
_KIND_RANGE = {
    "CHAN": (1, 4),
    "FUNC": (1, 16),
    "WMEM": (1, 4),
    "DIG": (0, 15),
    "POD": (1, 2),
    "BUS": (1, 4),
    "DIFF": (1, 2),
    "COMM": (3, 4),
}
_SINGLETONS = {"PODALL", "HISTOGRAM", "HIST", "AUX", "LINE", "CLOCK", "CLOC", "MTREND", "MTR", "MSPECTRUM", "MSP"}


def normalize_source(source: str | int) -> str:
    """Return the canonical short source name. Integers mean analog channels."""
    if isinstance(source, bool):
        raise ValidationError(f"Invalid source {source!r}")
    if isinstance(source, int):
        source = f"CHAN{source}"
    s = str(source).strip().upper().replace(" ", "")
    if s in _SINGLETONS:
        return {"HISTOGRAM": "HIST", "CLOCK": "CLOC", "MTREND": "MTR", "MSPECTRUM": "MSP"}.get(s, s)
    m = _SOURCE_RE.match(s)
    if not m:
        raise ValidationError(f"Unknown source {source!r}. Use e.g. 1, 'CHAN1', 'FUNC2', 'WMEM1', 'DIG0', 'POD1'.")
    kind = _KIND_SHORT[m.group("kind")]
    n = int(m.group("n"))
    lo, hi = _KIND_RANGE[kind]
    if not lo <= n <= hi:
        raise ValidationError(f"{kind}{n}: index must be {lo}..{hi}")
    return f"{kind}{n}"
