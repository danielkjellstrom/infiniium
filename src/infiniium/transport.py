"""I/O transports.

VisaTransport handles any VISA resource (USB, HiSLIP, VXI-11, socket), SocketTransport
talks raw SCPI on port 5025 without VISA, SimTransport talks to the built-in simulator.
"""

from __future__ import annotations

import abc
import re
import socket
import time
from typing import TYPE_CHECKING, Any

from . import errors
from .ieee488 import block_header_length, encode_block

if TYPE_CHECKING:  # pragma: no cover
    from .sim.simulator import SimulatedInfiniium

DEFAULT_TIMEOUT_S = 10.0
SOCKET_PORT = 5025


class Transport(abc.ABC):
    """Abstract link. All strings are ASCII SCPI without the terminator."""

    #: Human-readable interface kind: "USB", "HISLIP", "VXI11", "SOCKET", "SIM", ...
    interface: str = "?"
    resource: str = ""

    @abc.abstractmethod
    def write(self, command: str) -> None: ...

    @abc.abstractmethod
    def read(self) -> str: ...

    def query(self, command: str) -> str:
        self.write(command)
        return self.read()

    @abc.abstractmethod
    def query_block(self, command: str) -> bytes:
        """Send a query whose answer is an IEEE 488.2 block; return the payload bytes."""

    @abc.abstractmethod
    def write_block(self, command: str, data: bytes) -> None:
        """Send ``command`` followed by ``data`` encoded as a definite-length block."""

    @property
    @abc.abstractmethod
    def timeout(self) -> float:
        """I/O timeout in seconds."""

    @timeout.setter
    @abc.abstractmethod
    def timeout(self, seconds: float) -> None: ...

    def clear(self) -> None:
        """Device clear (abort pending output). Best effort."""

    @abc.abstractmethod
    def close(self) -> None: ...

    def __enter__(self) -> Transport:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def __repr__(self) -> str:
        return f"<{type(self).__name__} {self.interface} {self.resource!r}>"


def _interface_from_resource(resource: str) -> str:
    r = resource.upper()
    if r.startswith("USB"):
        return "USB"
    if r.startswith("TCPIP"):
        if "HISLIP" in r:
            return "HISLIP"
        if r.endswith("::SOCKET"):
            return "SOCKET"
        return "VXI11"
    if r.startswith("GPIB"):
        return "GPIB"
    return "VISA"


class VisaTransport(Transport):
    """Transport over PyVISA. Accepts any VISA resource string.

    Examples::

        VisaTransport("USB0::0x2A8D::0x900A::MY12345678::0::INSTR")
        VisaTransport("TCPIP0::192.168.1.50::hislip0::INSTR")
        VisaTransport("TCPIP0::192.168.1.50::inst0::INSTR")         # VXI-11
        VisaTransport("TCPIP0::192.168.1.50::5025::SOCKET")
        VisaTransport(resource, backend="@py")                      # force pyvisa-py
    """

    def __init__(
        self,
        resource: str,
        timeout: float = DEFAULT_TIMEOUT_S,
        backend: str | None = None,
        resource_manager: Any = None,
    ) -> None:
        try:
            import pyvisa
        except ImportError as exc:  # pragma: no cover - depends on environment
            raise errors.ConnectionError(
                "pyvisa is not installed. Install with `pip install infiniium[visa]` "
                "(or `infiniium[pyvisa-py]` for a pure-Python backend), or connect by "
                "IP address to use the built-in socket transport."
            ) from exc
        self._pyvisa = pyvisa
        self._inst: Any = None
        self.resource = resource
        self.interface = _interface_from_resource(resource)
        try:
            self._rm = resource_manager or (pyvisa.ResourceManager(backend) if backend else pyvisa.ResourceManager())
            self._inst = self._rm.open_resource(resource)
        except Exception as exc:  # pyvisa raises many types
            msg = f"Could not open {resource!r}: {exc}"
            if "LIBRARY_NFOUND" in str(exc) or "Could not locate a VISA implementation" in str(exc):
                msg += (
                    "\nNo working VISA library was found. Install or repair Keysight IO Libraries Suite,"
                    " or connect by IP address (raw socket, no VISA needed)."
                )
            raise errors.ConnectionError(msg) from exc
        self._inst.read_termination = "\n"
        self._inst.write_termination = "\n"
        self._inst.chunk_size = 1024 * 1024
        self.timeout = timeout

    @property
    def timeout(self) -> float:
        return float(self._inst.timeout) / 1000.0

    @timeout.setter
    def timeout(self, seconds: float) -> None:
        self._inst.timeout = int(seconds * 1000)

    def _wrap(self, exc: Exception, what: str) -> errors.InfiniiumError:
        if isinstance(exc, self._pyvisa.errors.VisaIOError) and "TMO" in str(exc.abbreviation):
            return errors.TimeoutError(f"Timeout during {what} on {self.resource}")
        return errors.ConnectionError(f"I/O error during {what} on {self.resource}: {exc}")

    def write(self, command: str) -> None:
        try:
            self._inst.write(command)
        except Exception as exc:
            raise self._wrap(exc, f"write {command!r}") from exc

    def read(self) -> str:
        try:
            return str(self._inst.read()).strip()
        except Exception as exc:
            raise self._wrap(exc, "read") from exc

    def query(self, command: str) -> str:
        try:
            return str(self._inst.query(command)).strip()
        except Exception as exc:
            raise self._wrap(exc, f"query {command!r}") from exc

    def query_block(self, command: str) -> bytes:
        try:
            data = self._inst.query_binary_values(
                command, datatype="B", container=bytes, header_fmt="ieee", expect_termination=True
            )
        except Exception as exc:
            raise self._wrap(exc, f"block query {command!r}") from exc
        return bytes(data)

    def write_block(self, command: str, data: bytes) -> None:
        try:
            self._inst.write_raw(command.encode("ascii") + b" " + encode_block(data) + b"\n")
        except Exception as exc:
            raise self._wrap(exc, f"block write {command!r}") from exc

    def clear(self) -> None:
        try:
            self._inst.clear()
        except Exception:
            pass

    def close(self) -> None:
        try:
            self._inst.close()
        except Exception:
            pass


class SocketTransport(Transport):
    """Raw SCPI over TCP (port 5025). Standard library only."""

    interface = "SOCKET"

    def __init__(self, host: str, port: int = SOCKET_PORT, timeout: float = DEFAULT_TIMEOUT_S) -> None:
        self.host = host
        self.port = port
        self.resource = f"{host}:{port}"
        self._buf = bytearray()
        try:
            self._sock = socket.create_connection((host, port), timeout=timeout)
        except OSError as exc:
            raise errors.ConnectionError(f"Could not connect to {host}:{port}: {exc}") from exc
        self._sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self._timeout = timeout
        self._sock.settimeout(timeout)

    @property
    def timeout(self) -> float:
        return self._timeout

    @timeout.setter
    def timeout(self, seconds: float) -> None:
        self._timeout = seconds
        self._sock.settimeout(seconds)

    def _send(self, data: bytes) -> None:
        try:
            self._sock.sendall(data)
        except TimeoutError as exc:
            raise errors.TimeoutError(f"Timeout sending to {self.resource}") from exc
        except OSError as exc:
            raise errors.ConnectionError(f"Send failed on {self.resource}: {exc}") from exc

    def _fill(self, deadline: float) -> None:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise errors.TimeoutError(f"Timeout reading from {self.resource}")
        self._sock.settimeout(remaining)
        try:
            chunk = self._sock.recv(1024 * 1024)
        except TimeoutError as exc:
            raise errors.TimeoutError(f"Timeout reading from {self.resource}") from exc
        except OSError as exc:
            raise errors.ConnectionError(f"Receive failed on {self.resource}: {exc}") from exc
        finally:
            self._sock.settimeout(self._timeout)
        if not chunk:
            raise errors.ConnectionError(f"{self.resource} closed the connection")
        self._buf += chunk

    def _read_exact(self, n: int, deadline: float) -> bytes:
        while len(self._buf) < n:
            self._fill(deadline)
        out = bytes(self._buf[:n])
        del self._buf[:n]
        return out

    def _read_line(self, deadline: float) -> bytes:
        while True:
            idx = self._buf.find(b"\n")
            if idx >= 0:
                line = bytes(self._buf[:idx])
                del self._buf[: idx + 1]
                return line
            self._fill(deadline)

    def write(self, command: str) -> None:
        self._send(command.encode("ascii") + b"\n")

    def read(self) -> str:
        return self._read_line(time.monotonic() + self._timeout).decode("ascii", "replace").strip()

    def query_block(self, command: str) -> bytes:
        self.write(command)
        deadline = time.monotonic() + self._timeout
        # skip leading whitespace, then parse the header
        while True:
            while not self._buf:
                self._fill(deadline)
            if self._buf[0] in b" \r\n\t":
                del self._buf[0]
                continue
            break
        while len(self._buf) < 2:
            self._fill(deadline)
        if self._buf[0:1] != b"#":
            line = self._read_line(deadline)
            raise errors.ProtocolError(f"Expected a block from {command!r}, got {line[:80]!r}")
        nd = self._buf[1:2]
        if nd == b"0":  # indefinite length, ends at newline
            del self._buf[:2]
            return self._read_line(deadline)
        if nd.isdigit():
            while len(self._buf) < 2 + int(nd):
                self._fill(deadline)
        header, length = block_header_length(bytes(self._buf[: 2 + (int(nd) if nd.isdigit() else 0)]))
        del self._buf[:header]
        payload = self._read_exact(length, deadline)
        # consume the response terminator
        try:
            if self._read_exact(1, time.monotonic() + 1.0) != b"\n":
                raise errors.ProtocolError("Missing newline after block")
        except errors.TimeoutError:
            pass
        return payload

    def write_block(self, command: str, data: bytes) -> None:
        self._send(command.encode("ascii") + b" " + encode_block(data) + b"\n")

    def clear(self) -> None:
        self._buf.clear()

    def close(self) -> None:
        try:
            self._sock.close()
        except OSError:
            pass


class SimTransport(Transport):
    """In-process link to :class:`infiniium.sim.SimulatedInfiniium` (no sockets)."""

    interface = "SIM"

    def __init__(self, instrument: SimulatedInfiniium | None = None, timeout: float = DEFAULT_TIMEOUT_S) -> None:
        from .sim.simulator import SimulatedInfiniium

        self.instrument = instrument or SimulatedInfiniium()
        self.resource = "SIM"
        self._timeout = timeout
        self._out: list[bytes] = []

    @property
    def timeout(self) -> float:
        return self._timeout

    @timeout.setter
    def timeout(self, seconds: float) -> None:
        self._timeout = seconds

    def write(self, command: str) -> None:
        self._out.extend(self.instrument.process(command.encode("ascii")))

    def _pop(self) -> bytes:
        if not self._out:
            raise errors.TimeoutError("Simulator has no response queued (query sent as write?)")
        return self._out.pop(0)

    def read(self) -> str:
        return self._pop().decode("ascii").strip()

    def query_block(self, command: str) -> bytes:
        from .ieee488 import decode_block

        self.write(command)
        return decode_block(self._pop())

    def write_block(self, command: str, data: bytes) -> None:
        self._out.extend(self.instrument.process(command.encode("ascii") + b" " + encode_block(data)))

    def clear(self) -> None:
        self._out.clear()

    def close(self) -> None:
        self._out.clear()


_HOST_RE = re.compile(r"^(?P<host>\[[0-9A-Fa-f:]+\]|[A-Za-z0-9._-]+)(?::(?P<port>\d+))?$")


def open_transport(
    resource: str,
    timeout: float = DEFAULT_TIMEOUT_S,
    backend: str | None = None,
) -> Transport:
    """Open a transport from a resource description.

    * ``"SIM"`` - built-in simulator.
    * ``"USB"`` - first Infiniium found on USB (needs VISA with USBTMC support).
    * ``"LAN"`` is not accepted: give an address.
    * Any string containing ``::`` - a VISA resource string (USB or LAN).
    * ``"192.168.1.50"`` / ``"scope.local"`` / ``"host:5025"`` - raw socket transport.
    """
    r = resource.strip()
    if r.upper() == "SIM":
        return SimTransport(timeout=timeout)
    if r.upper() == "USB":
        from .discovery import find_instruments

        found = [i for i in find_instruments(backend=backend) if i.interface == "USB"]
        if not found:
            raise errors.ConnectionError(
                "No Infiniium found on USB. Check the cable is in the rear 'USB DEVICE' port, "
                "the USB SCPI server is enabled (Utilities > Remote Setup), and a VISA with "
                "USBTMC support is installed."
            )
        return VisaTransport(found[0].resource, timeout=timeout, backend=backend)
    if "::" in r:
        return VisaTransport(r, timeout=timeout, backend=backend)
    m = _HOST_RE.match(r)
    if m:
        host = m.group("host").strip("[]")
        port = int(m.group("port") or SOCKET_PORT)
        return SocketTransport(host, port, timeout=timeout)
    raise errors.ValidationError(f"Do not know how to open {resource!r}")
