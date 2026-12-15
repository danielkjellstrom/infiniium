from __future__ import annotations

import re

import pytest

from infiniium import commands
from infiniium.errors import UnknownCommandError
from infiniium.ieee488 import short_form


def _expand(pattern: str, long: bool) -> str:
    """Concrete header for a catalog pattern (optional nodes included, <N> -> 1)."""
    p = pattern.replace("[", "").replace("]", "").replace("<N>", "1")
    return p if long else short_form(p)


@pytest.mark.parametrize("pattern", commands.patterns())
def test_every_entry_matches_its_own_long_and_short_form(pattern: str) -> None:
    for long in (True, False):
        h = _expand(pattern, long)
        entry = commands.lookup(h)
        assert entry is not None, h
        assert entry.pattern == pattern, (h, entry.pattern)
        assert commands.lookup(h.lower()) is entry


@pytest.mark.parametrize("pattern", commands.patterns())
def test_entries_have_flags_and_valid_syntax(pattern: str) -> None:
    entry = commands.lookup(_expand(pattern, True))
    assert entry is not None and (entry.command or entry.query)
    assert re.match(r"^(\*[A-Z]{3}|(:\[?[A-Z]+[a-z]*(<N>)?\]?)+)$", pattern.replace("[:", ":[")), pattern


def test_optional_nodes() -> None:
    assert commands.lookup(":ACQ:SRAT").pattern == ":ACQuire:SRATe[:ANALog]"  # type: ignore[union-attr]
    assert commands.lookup(":ACQ:SRAT:ANAL").pattern == ":ACQuire:SRATe[:ANALog]"  # type: ignore[union-attr]
    assert commands.lookup(":ACQ:COUN").pattern == ":ACQuire[:AVERage]:COUNt"  # type: ignore[union-attr]
    assert commands.lookup(":ACQ:AVER:COUN").pattern == ":ACQuire[:AVERage]:COUNt"  # type: ignore[union-attr]


@pytest.mark.parametrize(
    "good",
    [
        ":CHAN1:SCAL 0.5",
        ":CHANNEL4:SCALE?",
        ":chan2:offs -1",
        "*IDN?",
        "*RST",
        ":TIM:REF LEFT",
        ":DIG15:DISP 1",
        ":WAV:DATA? 1,1000",
        ":MEAS:VMAX? CHAN1",
        ":FUNC16:ADD CHAN1,CHAN2",
        ":FUNC3?",
        ":SYST:ERR? STR",
    ],
)
def test_valid(good: str) -> None:
    commands.validate(good)


@pytest.mark.parametrize(
    ("bad", "why"),
    [
        (":CHAN1:SCLE 1", "not in the command catalog"),  # typo
        (":CHANN1:SCAL 1", "not in the command catalog"),  # neither short nor long form
        (":CHAN:SCAL 1", "not in the command catalog"),  # missing suffix
        (":TRIG1:MODE EDGE", "not in the command catalog"),  # suffix where none allowed
        (":WAV:DATA 1", "query-only"),  # query used as command
        ("*IDN", "query-only"),
        (":RUN?", "no query form"),  # command used as query
        (":SINGLE?", "no query form"),
    ],
)
def test_invalid(bad: str, why: str) -> None:
    with pytest.raises(UnknownCommandError, match=why):
        commands.validate(bad)


def test_no_pattern_shadows_another() -> None:
    """Each concrete header resolves to exactly the entry it came from."""
    hits: dict[str, str] = {}
    for p in commands.patterns():
        h = _expand(p, True)
        matches = [e.pattern for e in commands.catalog() if e.regex.match(h.upper())]
        assert matches == [p], (h, matches)
        hits[h] = p
    assert len(hits) == len(commands.patterns())
