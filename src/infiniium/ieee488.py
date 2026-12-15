"""IEEE 488.2 block and value encoding."""

from __future__ import annotations

import math
import re
from collections.abc import Iterable

from .errors import ProtocolError, ValidationError

#: Value Infiniium returns when a measurement cannot be made.
INVALID_MEASUREMENT = 9.99999e37


def encode_block(data: bytes) -> bytes:
    """Encode ``data`` as an IEEE 488.2 definite-length arbitrary block (``#<n><len><data>``)."""
    length = str(len(data)).encode("ascii")
    if len(length) > 9:
        raise ValidationError("Block too large for a definite-length header (max 999,999,999 bytes)")
    return b"#" + str(len(length)).encode("ascii") + length + data


def block_header_length(buf: bytes) -> tuple[int, int]:
    """Return ``(header_size, payload_size)`` for a block starting at ``buf[0]``.

    ``payload_size`` is -1 for an indefinite-length block (``#0``), which runs to the
    final newline. Raises ProtocolError if ``buf`` does not start with a valid header.
    Needs at least 2 bytes (and the full header for definite blocks).
    """
    if len(buf) < 2 or buf[0:1] != b"#":
        raise ProtocolError(f"Expected IEEE 488.2 block header, got {buf[:16]!r}")
    ndigits_ch = buf[1:2]
    if not ndigits_ch.isdigit():
        raise ProtocolError(f"Bad block header digit count: {buf[:16]!r}")
    ndigits = int(ndigits_ch)
    if ndigits == 0:
        return 2, -1
    if len(buf) < 2 + ndigits:
        raise ProtocolError("Truncated block header")
    length_txt = buf[2 : 2 + ndigits]
    if not length_txt.isdigit():
        raise ProtocolError(f"Bad block length field: {length_txt!r}")
    return 2 + ndigits, int(length_txt)


def decode_block(buf: bytes) -> bytes:
    """Decode a complete IEEE 488.2 block (definite or indefinite) and return the payload.

    Leading whitespace and a trailing newline (the response terminator) are tolerated.
    """
    buf = buf.lstrip(b" \t\r\n")
    header, length = block_header_length(buf)
    if length < 0:  # indefinite: everything up to the terminating newline
        payload = buf[header:]
        return payload[:-1] if payload.endswith(b"\n") else payload
    end = header + length
    if len(buf) < end:
        raise ProtocolError(f"Block truncated: header promised {length} bytes, got {len(buf) - header}")
    trailing = buf[end:].strip(b"\r\n")
    if trailing:
        raise ProtocolError(f"Unexpected data after block: {trailing[:16]!r}")
    return buf[header:end]


def split_program_messages(buf: bytes) -> tuple[list[bytes], bytes]:
    """Split a byte stream from a controller into complete program messages.

    A message ends at an unquoted newline that is not inside an arbitrary block. Returns
    ``(messages, remainder)`` where remainder is an incomplete trailing message.
    Used by the simulator's socket server; exposed because it is protocol logic.
    """
    messages: list[bytes] = []
    start = 0
    i = 0
    quote: int | None = None
    block_end = -1  # end of last block; don't strip CR from block data
    n = len(buf)
    while i < n:
        c = buf[i]
        if quote is not None:
            if c == quote:
                quote = None
            i += 1
            continue
        if c in (0x22, 0x27):  # " or '
            quote = c
            i += 1
            continue
        if c == 0x23:  # '#': arbitrary block
            if i + 1 >= n:
                break
            nd_ch = buf[i + 1 : i + 2]
            if not nd_ch.isdigit():
                i += 1
                continue
            nd = int(nd_ch)
            if nd == 0:  # indefinite block runs to end of message
                j = buf.find(b"\n", i + 2)
                if j < 0:
                    break
                messages.append(buf[start:j])
                start = i = j + 1
                continue
            if i + 2 + nd > n:
                break
            length = int(buf[i + 2 : i + 2 + nd])
            end = i + 2 + nd + length
            if end > n:
                break
            i = block_end = end
            continue
        if c == 0x0A:  # newline terminates the message
            msg = buf[start:i]
            if block_end != i:
                msg = msg.rstrip(b"\r")
            if msg.strip():
                messages.append(msg)
            start = i + 1
        i += 1
    return messages, buf[start:]


def split_commands(message: str) -> list[str]:
    """Split one program message on unquoted ``;`` into individual commands.

    Relative headers after ``;`` (no leading colon) are expanded with the previous
    command's path, as SCPI specifies: ``:CHAN1:SCAL 1;OFFS 0`` -> ``:CHAN1:OFFS 0``.
    """
    parts: list[str] = []
    cur: list[str] = []
    quote: str | None = None
    for ch in message:
        if quote:
            cur.append(ch)
            if ch == quote:
                quote = None
            continue
        if ch in "\"'":
            quote = ch
            cur.append(ch)
        elif ch == ";":
            parts.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)
    tail = "".join(cur).strip()
    if tail:
        parts.append(tail)

    out: list[str] = []
    prefix = ""
    for p in parts:
        if not p:
            continue
        if p.startswith((":", "*")):
            out.append(p)
        else:
            out.append(prefix + p)
        header = out[-1].split(None, 1)[0]
        if header.startswith(":") and header.count(":") > 1:
            prefix = header.rsplit(":", 1)[0] + ":"
        elif header.startswith(":"):
            prefix = ":"
    return out


def format_number(value: float | int) -> str:
    """Format a number for a SCPI program message (no locale, no thousands separators)."""
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, int):
        return str(value)
    v = float(value)
    if not math.isfinite(v):
        raise ValidationError(f"Cannot send non-finite number {value!r}")
    return f"{v:.12G}"


def parse_number(text: str) -> float:
    """Parse an NR1/NR2/NR3 response (``'1.5E-03'``, ``'+2'``, ``'9.99999E+37'``)."""
    t = text.strip().strip('"')
    try:
        return float(t)
    except ValueError as exc:
        raise ProtocolError(f"Expected a number, got {text!r}") from exc


def parse_int(text: str) -> int:
    """Parse an integer response; accepts ``'1000'`` and ``'1.0E+3'``."""
    v = parse_number(text)
    if not v.is_integer():
        raise ProtocolError(f"Expected an integer, got {text!r}")
    return int(v)


def parse_bool(text: str) -> bool:
    """Parse a boolean response (``1``/``0``/``ON``/``OFF``)."""
    t = text.strip().upper()
    if t in ("1", "ON", "+1"):
        return True
    if t in ("0", "OFF", "+0"):
        return False
    raise ProtocolError(f"Expected a boolean, got {text!r}")


def format_bool(value: bool) -> str:
    return "1" if value else "0"


def quote_string(value: str) -> str:
    """Quote a string argument SCPI-style (double quotes doubled inside)."""
    return '"' + value.replace('"', '""') + '"'


def unquote_string(text: str) -> str:
    t = text.strip()
    if len(t) >= 2 and t[0] == t[-1] and t[0] in "\"'":
        q = t[0]
        return t[1:-1].replace(q + q, q)
    return t


def parse_csv(text: str) -> list[str]:
    """Split a comma-separated response, honouring quoted fields."""
    out: list[str] = []
    cur: list[str] = []
    quote: str | None = None
    for ch in text.strip():
        if quote:
            cur.append(ch)
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
            cur.append(ch)
        elif ch == ",":
            out.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)
    out.append("".join(cur).strip())
    return out


def is_invalid_measurement(value: float) -> bool:
    """True for Infiniium's 'could not measure' sentinel (9.99999E+37) or NaN."""
    return math.isnan(value) or abs(value) >= 9.9e37


_MNEMONIC_RE = re.compile(r"^([A-Z*?]+)([a-z]*)(<\w+>|\d*)$")


def short_form(header: str) -> str:
    """Reduce a mixed-case catalog header (``:CHANnel<N>:SCALe``) to its short form (``:CHAN<N>:SCAL``)."""
    parts = header.split(":")
    out: list[str] = []
    for p in parts:
        m = _MNEMONIC_RE.match(p)
        out.append(m.group(1) + m.group(3) if m else p)
    return ":".join(out)


def join_args(args: Iterable[str]) -> str:
    return ",".join(args)
