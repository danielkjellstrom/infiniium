"""Helpers for testing code that drives the scope, without hardware."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .transport import SimTransport, Transport

if TYPE_CHECKING:  # pragma: no cover
    from .scope import Infiniium


class RecordingTransport(Transport):
    """Forward to ``inner`` and keep a log of everything sent."""

    def __init__(self, inner: Transport) -> None:
        self.inner = inner
        self.interface = inner.interface
        self.resource = inner.resource
        self.sent: list[str] = []

    @property
    def writes(self) -> list[str]:
        """Commands (not queries), excluding the driver's own error-queue polling."""
        return [c for c in self.sent if not c.split()[0].endswith("?")]

    @property
    def queries(self) -> list[str]:
        return [c for c in self.sent if c.split()[0].endswith("?") and not c.startswith(":SYSTem:ERRor?")]

    def reset(self) -> None:
        self.sent.clear()

    def write(self, command: str) -> None:
        self.sent.append(command)
        self.inner.write(command)

    def read(self) -> str:
        return self.inner.read()

    def query(self, command: str) -> str:
        self.sent.append(command)
        return self.inner.query(command)

    def query_block(self, command: str) -> bytes:
        self.sent.append(command)
        return self.inner.query_block(command)

    def write_block(self, command: str, data: bytes) -> None:
        self.sent.append(f"{command} <block {len(data)} bytes>")
        self.inner.write_block(command, data)

    @property
    def timeout(self) -> float:
        return self.inner.timeout

    @timeout.setter
    def timeout(self, seconds: float) -> None:
        self.inner.timeout = seconds

    def clear(self) -> None:
        self.inner.clear()

    def close(self) -> None:
        self.inner.close()


def simulated_scope(**kwargs: Any) -> tuple[Infiniium, RecordingTransport]:
    """Return ``(scope, recorder)`` connected to a fresh simulator."""
    from .scope import Infiniium

    rec = RecordingTransport(SimTransport())
    scope = Infiniium(rec, **kwargs)
    rec.reset()
    return scope, rec
