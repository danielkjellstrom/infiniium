"""Descriptors mapping SCPI settings to properties."""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Any, Generic, TypeVar, overload

from .errors import ProtocolError, ValidationError
from .ieee488 import (
    format_bool,
    format_number,
    parse_bool,
    parse_int,
    parse_number,
    quote_string,
    unquote_string,
)

if TYPE_CHECKING:  # pragma: no cover
    from .scope import Infiniium

T = TypeVar("T")


class Node:
    """Base for anything that sends commands through a scope (subsystems, channels...).

    ``_prefix_args`` fills ``{n}`` in header templates.
    """

    def __init__(self, scope: Infiniium, **fmt: Any) -> None:
        self._scope = scope
        self._fmt_args = fmt

    def _h(self, template: str) -> str:
        return template.format(**self._fmt_args)

    def _write(self, command: str) -> None:
        self._scope.write(command)

    def _query(self, command: str) -> str:
        return self._scope.query(command)


def _short(token: str) -> str:
    m = re.match(r"^([A-Z0-9]+)", token)
    return m.group(1) if m else token.upper()


class EnumSpec:
    """Keyword choices written SCPI-style, e.g. ``("LEFT", "CENTer", "RIGHt")``.

    Users may pass the long or short form in any case; queries map back to the long form
    in upper case (``"CENTER"``).
    """

    def __init__(self, choices: Sequence[str]) -> None:
        self.choices = tuple(choices)
        self._lookup: dict[str, str] = {}
        for c in self.choices:
            long_ = c.upper()
            self._lookup[long_] = long_
            self._lookup[_short(c)] = long_

    def canonical(self, value: str) -> str:
        key = str(value).strip().upper()
        if key not in self._lookup:
            raise ValidationError(f"{value!r} is not one of {', '.join(c.upper() for c in self.choices)}")
        return self._lookup[key]

    def to_scpi(self, value: str) -> str:
        return self.canonical(value)

    def parse(self, text: str) -> str:
        t = unquote_string(text).upper()
        return self._lookup.get(t, t)


class Setting(Generic[T]):
    """A SCPI setting exposed as a property.

    Args:
        header: command header template, e.g. ``":CHANnel{n}:SCALe"``.
        to_scpi: converts a Python value to the argument text (may validate).
        parse: converts the query answer to a Python value.
        readonly: no setter.
        doc: docstring shown by help().
    """

    def __init__(
        self,
        header: str,
        to_scpi: Callable[[Any], str] | None,
        parse: Callable[[str], T],
        doc: str = "",
        readonly: bool = False,
    ) -> None:
        self.header = header
        self.to_scpi = to_scpi
        self.parse = parse
        self.readonly = readonly or to_scpi is None
        self.__doc__ = doc
        self.name = ""

    def __set_name__(self, owner: type, name: str) -> None:
        self.name = name

    @overload
    def __get__(self, obj: None, owner: type) -> Setting[T]: ...
    @overload
    def __get__(self, obj: Node, owner: type) -> T: ...

    def __get__(self, obj: Node | None, owner: type) -> Setting[T] | T:
        if obj is None:
            return self
        return self.parse(obj._query(obj._h(self.header) + "?"))

    def __set__(self, obj: Node, value: Any) -> None:
        if self.readonly or self.to_scpi is None:
            raise AttributeError(f"{self.name} is read-only")
        obj._write(f"{obj._h(self.header)} {self.to_scpi(value)}")


def _check_range(value: float, lo: float | None, hi: float | None, name: str) -> None:
    if not math.isfinite(value):
        raise ValidationError(f"{name}: {value!r} is not a finite number")
    if lo is not None and value < lo:
        raise ValidationError(f"{name}: {value!r} is below the minimum {lo!r}")
    if hi is not None and value > hi:
        raise ValidationError(f"{name}: {value!r} is above the maximum {hi!r}")


def float_setting(
    header: str,
    doc: str = "",
    lo: float | None = None,
    hi: float | None = None,
    readonly: bool = False,
    positive: bool = False,
) -> Setting[float]:
    def to_scpi(v: Any) -> str:
        try:
            f = float(v)
        except (TypeError, ValueError) as exc:
            raise ValidationError(f"{header}: expected a number, got {v!r}") from exc
        _check_range(f, lo, hi, header)
        if positive and f <= 0:
            raise ValidationError(f"{header}: must be > 0, got {v!r}")
        return format_number(f)

    return Setting(header, None if readonly else to_scpi, parse_number, doc, readonly)


def int_setting(
    header: str, doc: str = "", lo: int | None = None, hi: int | None = None, readonly: bool = False
) -> Setting[int]:
    def to_scpi(v: Any) -> str:
        if isinstance(v, bool) or not isinstance(v, (int, float)) or float(v) != int(v):
            raise ValidationError(f"{header}: expected an integer, got {v!r}")
        _check_range(float(v), lo, hi, header)
        return str(int(v))

    return Setting(header, None if readonly else to_scpi, parse_int, doc, readonly)


def bool_setting(header: str, doc: str = "", readonly: bool = False) -> Setting[bool]:
    def to_scpi(v: Any) -> str:
        if isinstance(v, str):
            return format_bool(parse_bool(v))
        if not isinstance(v, (bool, int)) or v not in (0, 1):
            raise ValidationError(f"{header}: expected a bool, got {v!r}")
        return format_bool(bool(v))

    return Setting(header, None if readonly else to_scpi, parse_bool, doc, readonly)


def enum_setting(header: str, choices: Sequence[str], doc: str = "", readonly: bool = False) -> Setting[str]:
    spec = EnumSpec(choices)
    return Setting(header, None if readonly else spec.to_scpi, spec.parse, doc, readonly)


def string_setting(header: str, doc: str = "", max_len: int | None = None, readonly: bool = False) -> Setting[str]:
    def to_scpi(v: Any) -> str:
        s = str(v)
        if max_len is not None and len(s) > max_len:
            raise ValidationError(f"{header}: string longer than {max_len} characters")
        if not s.isascii():
            raise ValidationError(f"{header}: only ASCII text is allowed")
        return quote_string(s)

    return Setting(header, None if readonly else to_scpi, unquote_string, doc, readonly)


def float_or_keyword_setting(
    header: str,
    keywords: Sequence[str],
    doc: str = "",
    lo: float | None = None,
    hi: float | None = None,
) -> Setting[float | str]:
    """Numeric setting that also accepts keywords such as AUTO or MAX."""
    spec = EnumSpec(keywords)

    def to_scpi(v: Any) -> str:
        if isinstance(v, str):
            try:
                return spec.canonical(v)
            except ValidationError:
                pass
            try:
                v = float(v)
            except ValueError as exc:
                raise ValidationError(f"{header}: expected a number or one of {keywords}, got {v!r}") from exc
        if isinstance(v, bool):
            raise ValidationError(f"{header}: expected a number or one of {keywords}, got {v!r}")
        f = float(v)
        _check_range(f, lo, hi, header)
        return format_number(f)

    def parse(text: str) -> float | str:
        try:
            return parse_number(text)
        except ProtocolError:
            return spec.parse(text)

    return Setting(header, to_scpi, parse, doc)
