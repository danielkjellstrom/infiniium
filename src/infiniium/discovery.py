"""Find Infiniium oscilloscopes reachable through VISA."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

#: USB vendor IDs: Keysight (current) and Agilent (older firmware/units).
KEYSIGHT_USB_VIDS = (0x2A8D, 0x0957)


@dataclass(frozen=True)
class FoundInstrument:
    resource: str
    interface: str
    idn: str | None = None

    @property
    def model(self) -> str | None:
        if not self.idn:
            return None
        parts = [p.strip() for p in self.idn.split(",")]
        return parts[1] if len(parts) > 1 else None


def _is_keysight_usb(resource: str) -> bool:
    m = re.match(r"USB\d*::(0x[0-9A-Fa-f]+|\d+)::", resource, re.IGNORECASE)
    if not m:
        return False
    vid = int(m.group(1), 0)
    return vid in KEYSIGHT_USB_VIDS


def find_instruments(
    backend: str | None = None, identify: bool = True, query: str = "?*::INSTR"
) -> list[FoundInstrument]:
    """List VISA resources that look like Infiniium scopes.

    USB resources are filtered by Keysight/Agilent vendor ID. With ``identify=True`` each
    candidate is opened and asked ``*IDN?``; only those reporting a Keysight/Agilent
    oscilloscope model (DSO/MSO/DSA/UXR/EXR/MXR...) are returned.

    LAN instruments are found only if VISA already knows them (e.g. added in Keysight
    Connection Expert); VISA cannot scan a subnet by itself.
    """
    try:
        import pyvisa
    except ImportError:  # pragma: no cover
        return []
    from .transport import _interface_from_resource

    rm = pyvisa.ResourceManager(backend) if backend else pyvisa.ResourceManager()
    try:
        resources = list(rm.list_resources(query))
    except Exception:
        resources = []
    found: list[FoundInstrument] = []
    for res in resources:
        iface = _interface_from_resource(res)
        if iface == "USB" and not _is_keysight_usb(res):
            continue
        if iface not in ("USB", "HISLIP", "VXI11", "SOCKET"):
            continue
        idn: str | None = None
        if identify:
            try:
                inst: Any = rm.open_resource(res)
                inst.timeout = 2000
                inst.read_termination = "\n"
                inst.write_termination = "\n"
                idn = str(inst.query("*IDN?")).strip()
                inst.close()
            except Exception:
                continue
            if not re.search(r"(KEYSIGHT|AGILENT)", idn, re.IGNORECASE):
                continue
            if not re.search(r",\s*(DSO|MSO|DSA|UXR|EXR|MXR)", idn, re.IGNORECASE):
                continue
        found.append(FoundInstrument(res, iface, idn))
    return found
