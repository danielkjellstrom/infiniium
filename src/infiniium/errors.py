"""Exceptions."""

from __future__ import annotations

import builtins


class InfiniiumError(Exception):
    """Base class for every error raised by this package."""


class ConnectionError(InfiniiumError, builtins.ConnectionError):
    """The instrument could not be reached, or the link dropped.

    Also a builtin ``ConnectionError``, so either name catches it.
    """


class TimeoutError(InfiniiumError, builtins.TimeoutError):
    """The instrument did not answer in time (I/O timeout or acquisition timeout).

    Also a builtin ``TimeoutError``, so either name catches it.
    """


class ProtocolError(InfiniiumError):
    """The instrument sent something that does not follow IEEE 488.2 / SCPI framing."""


class InstrumentError(InfiniiumError):
    """The instrument put one or more entries in its error queue (:SYSTem:ERRor?).

    Attributes:
        errors: list of (code, message) tuples, oldest first.
        command: the command that was sent just before the errors were read, if known.
    """

    def __init__(self, errors: list[tuple[int, str]], command: str | None = None) -> None:
        self.errors = list(errors)
        self.command = command
        detail = "; ".join(f"{code}: {msg}" for code, msg in self.errors)
        where = f" after {command!r}" if command else ""
        super().__init__(f"Instrument reported error(s){where}: {detail}")


class ValidationError(InfiniiumError, ValueError):
    """An argument was rejected locally, before anything was sent to the instrument."""


class UnknownCommandError(ValidationError):
    """A SCPI header is not in the command catalog (only raised when strict checking is on)."""
