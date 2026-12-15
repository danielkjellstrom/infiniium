"""Main driver class."""

from __future__ import annotations

import logging
import re
import threading
import time
from collections import deque
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

from . import commands, errors
from .ieee488 import parse_bool, parse_csv, parse_int, unquote_string
from .sources import normalize_source
from .subsystems import (
    Acquire,
    Channel,
    DigitalChannel,
    Disk,
    Display,
    Function,
    Marker,
    Measure,
    System,
    Timebase,
    Trigger,
    WaveformSubsystem,
)
from .transport import DEFAULT_TIMEOUT_S, Transport, open_transport
from .waveform import Waveform

log = logging.getLogger("infiniium")

_BW_FROM_MODEL = {"054": 500e6, "104": 1e9, "204": 2e9, "254": 2.5e9, "404": 4e9, "604": 6e9, "804": 8e9}


@dataclass(frozen=True)
class Identity:
    manufacturer: str
    model: str
    serial: str
    firmware: str

    @classmethod
    def parse(cls, idn: str) -> Identity:
        parts = [p.strip() for p in idn.split(",")] + ["", "", "", ""]
        return cls(*parts[:4])


@dataclass(frozen=True)
class ModelInfo:
    """What the connected model can do (derived from the model number)."""

    model: str
    analog_channels: int
    digital_channels: int
    bandwidth_hz: float | None
    is_s_series: bool

    @classmethod
    def from_model(cls, model: str) -> ModelInfo:
        m = re.match(r"^(DSO|MSO)S(\d{3})A$", model.upper())
        if m:
            return cls(model, 4, 16 if m.group(1) == "MSO" else 0, _BW_FROM_MODEL.get(m.group(2)), True)
        mso = model.upper().startswith("MSO")
        return cls(model, 4, 16 if mso else 0, None, False)


class Infiniium:
    """Keysight Infiniium S-Series oscilloscope (written for the MSOS804A).

    Open with :meth:`connect`::

        with Infiniium.connect("TCPIP0::192.168.1.50::hislip0::INSTR") as scope:
            scope.ch1.setup(scale=0.5, offset=2.5)
            wf = scope.capture(1)

    Args:
        transport: an open :class:`~infiniium.transport.Transport`.
        check_errors: after every write, read ``:SYSTem:ERRor?`` and raise
            :class:`~infiniium.errors.InstrumentError` if the scope complained.
        validate: refuse commands that are not in the catalog (catches typos locally).
        init: put the scope in the state the driver expects (headers off, clear status).
    """

    def __init__(
        self, transport: Transport, check_errors: bool = True, validate: bool = True, init: bool = True
    ) -> None:
        self.transport = transport
        self.check_errors = check_errors
        self.validate = validate
        self.history: deque[str] = deque(maxlen=500)
        self._lock = threading.RLock()

        self.timebase = Timebase(self)
        self.trigger = Trigger(self)
        self.acquire = Acquire(self)
        self.waveform = WaveformSubsystem(self)
        self.measure = Measure(self)
        self.display = Display(self)
        self.disk = Disk(self)
        self.system = System(self)

        self._idn: Identity | None = None
        self._info: ModelInfo | None = None
        self._channels: dict[int, Channel] = {}
        self._digital: dict[int, DigitalChannel] = {}
        self._functions: dict[int, Function] = {}
        self._markers: dict[int, Marker] = {}
        if init:
            self.initialize()

    @classmethod
    def connect(
        cls,
        resource: str = "USB",
        timeout: float = DEFAULT_TIMEOUT_S,
        backend: str | None = None,
        **kwargs: Any,
    ) -> Infiniium:
        """Connect over USB or LAN.

        ``resource`` may be:

        * ``"USB"`` - first Infiniium on USB (VISA with USBTMC needed);
        * a VISA string - ``"USB0::0x2A8D::...::INSTR"``, ``"TCPIP0::<ip>::hislip0::INSTR"``,
          ``"TCPIP0::<ip>::inst0::INSTR"`` (VXI-11), ``"TCPIP0::<ip>::5025::SOCKET"``;
        * a bare IP / hostname (``"192.168.1.50"``) - raw socket, no VISA needed;
        * ``"SIM"`` - the built-in simulator.

        ``backend`` selects the VISA library: None = default (Keysight/NI if installed,
        else pyvisa-py), ``"@py"`` = pure Python, or a path to a VISA DLL/.so.
        """
        transport = open_transport(resource, timeout=timeout, backend=backend)
        try:
            return cls(transport, **kwargs)
        except Exception:
            transport.close()
            raise

    def initialize(self) -> None:
        """Headers off, short form answers, status cleared; read identity."""
        self.transport.clear()
        try:
            self.write("*CLS", check=False)
            self.write(":SYSTem:HEADer OFF", check=False)
            self.write(":SYSTem:LONGform OFF", check=False)
            self.read_errors()  # discard anything stale
            idn = self.idn
        except errors.TimeoutError as exc:
            raise errors.TimeoutError(
                f"{exc}. The scope is not answering. If an earlier script left it waiting for a "
                "trigger, press Force Trigger on the scope (or restart the Infiniium application)."
            ) from exc
        if not re.search(r"(KEYSIGHT|AGILENT)", idn.manufacturer.upper()):
            log.warning("Connected device does not identify as Keysight/Agilent: %s", idn)
        info = self.info
        if not info.is_s_series:
            log.warning("Model %s is not an Infiniium S-Series; most commands should still work.", info.model)

    def close(self) -> None:
        self.transport.close()

    def __enter__(self) -> Infiniium:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def __repr__(self) -> str:
        model = self._idn.model if self._idn else "?"
        return f"<Infiniium {model} via {self.transport.interface} {self.transport.resource!r}>"

    def _check(self, command: str, validate: bool | None) -> None:
        if self.validate if validate is None else validate:
            for part in _split_for_validation(command):
                commands.validate(part)

    def write(self, command: str, check: bool | None = None, validate: bool | None = None) -> None:
        """Send a command. Raises InstrumentError if the scope reports an error (when checking)."""
        self._check(command, validate)
        with self._lock:
            log.debug("-> %s", command)
            self.history.append(command)
            self.transport.write(command)
            if self.check_errors if check is None else check:
                errs = self.read_errors()
                if errs:
                    raise errors.InstrumentError(errs, command)

    def query(self, command: str, validate: bool | None = None) -> str:
        """Send a query and return the stripped answer text."""
        self._check(command, validate)
        with self._lock:
            log.debug("-> %s", command)
            self.history.append(command)
            try:
                answer = self.transport.query(command)
            except errors.TimeoutError:
                self._raise_with_queue(command)
                raise
            log.debug("<- %s", answer if len(answer) < 200 else answer[:200] + "...")
            return answer

    def query_with_header(self, command: str, validate: bool | None = None) -> str:
        """Query with response headers temporarily on (some answers are incomplete without)."""
        self._check(command, validate)
        with self._lock:
            self.history.append(command)
            self.transport.write(":SYSTem:HEADer ON")
            try:
                return self.transport.query(command)
            finally:
                self.transport.write(":SYSTem:HEADer OFF")

    def query_block(self, command: str, validate: bool | None = None) -> bytes:
        """Send a query that returns an IEEE 488.2 block; return the payload."""
        self._check(command, validate)
        with self._lock:
            log.debug("-> %s (block)", command)
            self.history.append(command)
            try:
                data = self.transport.query_block(command)
            except (errors.TimeoutError, errors.ProtocolError):
                self._raise_with_queue(command)
                raise
            log.debug("<- %d bytes", len(data))
            return data

    def write_block(self, command: str, data: bytes, check: bool | None = None) -> None:
        self._check(command, None)
        with self._lock:
            self.history.append(f"{command} <{len(data)} bytes>")
            self.transport.write_block(command, data)
            if self.check_errors if check is None else check:
                errs = self.read_errors()
                if errs:
                    raise errors.InstrumentError(errs, command)

    def _raise_with_queue(self, command: str) -> None:
        """After a failed query, report the instrument's own error if it has one."""
        try:
            self.transport.clear()
            errs = self.read_errors()
        except errors.InfiniiumError:
            return
        if errs:
            raise errors.InstrumentError(errs, command)

    def read_errors(self, max_entries: int = 50) -> list[tuple[int, str]]:
        """Drain ``:SYSTem:ERRor? STRing`` and return ``[(code, message), ...]``."""
        out: list[tuple[int, str]] = []
        with self._lock:
            for _ in range(max_entries):
                text = self.transport.query(":SYSTem:ERRor? STRing")
                fields = parse_csv(text)
                try:
                    code = parse_int(fields[0])
                except errors.ProtocolError:
                    out.append((-1, text))
                    break
                if code == 0:
                    break
                out.append((code, unquote_string(fields[1]) if len(fields) > 1 else ""))
        return out

    @property
    def timeout(self) -> float:
        return self.transport.timeout

    @timeout.setter
    def timeout(self, seconds: float) -> None:
        self.transport.timeout = seconds

    @contextmanager
    def temporary_timeout(self, seconds: float) -> Iterator[None]:
        old = self.transport.timeout
        self.transport.timeout = seconds
        try:
            yield
        finally:
            self.transport.timeout = old

    @property
    def idn(self) -> Identity:
        if self._idn is None:
            self._idn = Identity.parse(self.query("*IDN?"))
        return self._idn

    @property
    def info(self) -> ModelInfo:
        if self._info is None:
            self._info = ModelInfo.from_model(self.idn.model)
        return self._info

    @property
    def options(self) -> list[str]:
        return [o for o in (unquote_string(x) for x in parse_csv(self.query("*OPT?"))) if o and o != "0"]

    def self_test(self) -> int:
        """Run ``*TST?`` (takes minutes; disconnect inputs first). 0 means pass."""
        with self.temporary_timeout(max(self.timeout, 600.0)):
            return parse_int(self.query("*TST?"))

    def channel(self, n: int) -> Channel:
        if not 1 <= n <= self.info.analog_channels:
            raise errors.ValidationError(f"Channel must be 1..{self.info.analog_channels}")
        if n not in self._channels:
            self._channels[n] = Channel(self, n)
        return self._channels[n]

    @property
    def channels(self) -> list[Channel]:
        return [self.channel(i) for i in range(1, self.info.analog_channels + 1)]

    ch1 = property(lambda self: self.channel(1))
    ch2 = property(lambda self: self.channel(2))
    ch3 = property(lambda self: self.channel(3))
    ch4 = property(lambda self: self.channel(4))

    def digital(self, n: int) -> DigitalChannel:
        if self.info.digital_channels == 0:
            raise errors.ValidationError(f"{self.info.model} has no digital channels")
        if not 0 <= n < self.info.digital_channels:
            raise errors.ValidationError(f"Digital channel must be 0..{self.info.digital_channels - 1}")
        if n not in self._digital:
            self._digital[n] = DigitalChannel(self, n)
        return self._digital[n]

    def enable_digital(self, on: bool = True) -> None:
        """Turn the 16 digital channels on/off as a group (MSO)."""
        if self.info.digital_channels == 0:
            raise errors.ValidationError(f"{self.info.model} has no digital channels")
        self.write(":ENABle DIGital" if on else ":DISable DIGital")

    def marker(self, k: int) -> Marker:
        if not 1 <= k <= 60:
            raise errors.ValidationError("Marker must be 1..60")
        if k not in self._markers:
            self._markers[k] = Marker(self, k)
        return self._markers[k]

    def markers_off(self, count: int = 10) -> None:
        """Disable markers 1..``count``."""
        for k in range(1, count + 1):
            self.marker(k).enabled = False

    def function(self, n: int) -> Function:
        if not 1 <= n <= 16:
            raise errors.ValidationError("Function must be 1..16")
        if n not in self._functions:
            self._functions[n] = Function(self, n)
        return self._functions[n]

    def view(self, source: str | int) -> None:
        """Turn a source on (channel, function, memory, digital, pod)."""
        self.write(f":VIEW {normalize_source(source)}")

    def blank(self, source: str | int) -> None:
        """Turn a source off."""
        self.write(f":BLANk {normalize_source(source)}")

    def is_on(self, source: str | int) -> bool:
        return parse_bool(self.query(f":STATus? {normalize_source(source)}"))

    def reset(self) -> None:
        """``*RST`` then re-apply driver settings (headers off)."""
        with self.temporary_timeout(max(self.timeout, 30.0)):
            self.write("*RST", check=False)
            self.wait_opc()
        self.initialize()

    def default_setup(self) -> None:
        """Front-panel Default Setup (``:SYSTem:PRESet DEFault``)."""
        with self.temporary_timeout(max(self.timeout, 30.0)):
            self.write(":SYSTem:PRESet DEFault", check=False)
            self.wait_opc()
        self.initialize()

    def autoscale(self) -> None:
        with self.temporary_timeout(max(self.timeout, 30.0)):
            self.write(":AUToscale", check=False)
            self.wait_opc()
        errs = self.read_errors()
        if errs:
            raise errors.InstrumentError(errs, ":AUToscale")

    def clear_display(self) -> None:
        self.write(":CDISplay")

    def wait_opc(self) -> None:
        """Wait until previous commands are parsed (``*OPC?``). Not an acquisition wait."""
        self.query("*OPC?")

    @contextmanager
    def preserved_setup(self) -> Iterator[bytes]:
        """Restore the full instrument setup on exit, also if the block raises."""
        blob = self.system.get_setup()
        try:
            yield blob
        finally:
            self.system.set_setup(blob)

    def run(self) -> None:
        self.write(":RUN")

    def stop(self) -> None:
        self.write(":STOP")

    @property
    def run_state(self) -> str:
        """``"RUN"``, ``"STOP"`` or ``"SING"``."""
        return self.query(":RSTate?").strip().upper()

    def single(self) -> None:
        """Arm one acquisition and return immediately (use :meth:`wait_for_acquisition`)."""
        # reading :PDER? clears it, so a stale "done" can't be mistaken for this acquisition
        self.write(":STOP")
        self.wait_opc()
        self.query(":PDER?")
        self.write(":SINGle")

    def acquisition_done(self) -> bool:
        """Non-blocking: True when the last acquisition *and* its processing are complete.

        Reading clears the flag, so call it in a polling loop only.
        """
        return parse_bool(self.query(":PDER?"))

    def wait_for_acquisition(self, timeout: float = 10.0, poll_interval: float = 0.02) -> None:
        """Poll until the armed acquisition has triggered and been processed.

        Raises :class:`~infiniium.errors.TimeoutError` if no trigger arrives in ``timeout``
        seconds (the scope stays armed; call :meth:`stop` or :meth:`trigger.force`).
        """
        deadline = time.monotonic() + timeout
        while True:
            if self.acquisition_done():
                return
            if time.monotonic() > deadline:
                raise errors.TimeoutError(
                    f"No completed acquisition within {timeout} s (no trigger? try trigger.sweep = 'AUTO')"
                )
            time.sleep(poll_interval)

    def digitize(self, *sources: str | int, timeout: float = 30.0) -> None:
        """Turn on ``sources`` (if given), take one acquisition and wait for it.

        Uses :SINGle and polling rather than :DIGitize, which blocks the scope until it
        triggers. If nothing triggers within ``timeout`` the scope is stopped and
        TimeoutError is raised.
        """
        for s in sources:
            self.view(s)
        self.single()
        try:
            self.wait_for_acquisition(timeout=timeout)
        except errors.TimeoutError:
            self.stop()
            raise

    def capture(
        self,
        sources: str | int | Sequence[str | int] = 1,
        timeout: float = 10.0,
        force_trigger_after: float | None = None,
        **fetch_kwargs: Any,
    ) -> Waveform | dict[str, Waveform]:
        """Arm a single acquisition, wait for it, and return waveform(s).

        Args:
            sources: one source -> one :class:`Waveform`; a list -> ``{"CHAN1": wf, ...}``.
            timeout: seconds to wait for a trigger.
            force_trigger_after: if set, send ``*TRG`` after this many seconds without a trigger.
            fetch_kwargs: passed to :meth:`WaveformSubsystem.fetch` (``fmt``, ``chunk_points``...).
        """
        self.single()
        if force_trigger_after is not None:
            try:
                self.wait_for_acquisition(timeout=force_trigger_after)
            except errors.TimeoutError:
                self.trigger.force()
                self.wait_for_acquisition(timeout=max(timeout - force_trigger_after, 1.0))
        else:
            self.wait_for_acquisition(timeout=timeout)
        if isinstance(sources, (str, int)):
            return self.waveform.fetch(sources, **fetch_kwargs)
        return self.waveform.fetch_many(list(sources), **fetch_kwargs)

    def screenshot(self, path: str | None = None, fmt: str = "PNG") -> bytes:
        return self.display.screenshot(path, fmt)


def _split_for_validation(command: str) -> list[str]:
    from .ieee488 import split_commands

    return split_commands(command.split("#", 1)[0]) if "#" in command else split_commands(command)
