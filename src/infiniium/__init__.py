"""Keysight Infiniium S-Series oscilloscope control over USB and LAN."""

from __future__ import annotations

__version__ = "0.1.0"

from .errors import (
    ConnectionError,
    InfiniiumError,
    InstrumentError,
    ProtocolError,
    TimeoutError,
    UnknownCommandError,
    ValidationError,
)
from .scope import Identity, Infiniium, ModelInfo
from .sources import normalize_source
from .transport import SimTransport, SocketTransport, Transport, VisaTransport, open_transport
from .waveform import Preamble, Waveform

__all__ = [
    "ConnectionError",
    "Identity",
    "Infiniium",
    "InfiniiumError",
    "InstrumentError",
    "ModelInfo",
    "Preamble",
    "ProtocolError",
    "SimTransport",
    "SocketTransport",
    "TimeoutError",
    "Transport",
    "UnknownCommandError",
    "ValidationError",
    "VisaTransport",
    "Waveform",
    "__version__",
    "normalize_source",
    "open_transport",
]
