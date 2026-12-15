from __future__ import annotations

import math

import pytest
from hypothesis import given
from hypothesis import strategies as st

from infiniium.errors import ProtocolError, ValidationError
from infiniium.ieee488 import (
    block_header_length,
    decode_block,
    encode_block,
    format_number,
    is_invalid_measurement,
    parse_bool,
    parse_csv,
    parse_int,
    parse_number,
    quote_string,
    short_form,
    split_commands,
    split_program_messages,
    unquote_string,
)


class TestBlocks:
    def test_encode(self) -> None:
        assert encode_block(b"abc") == b"#13abc"
        assert encode_block(b"x" * 4000).startswith(b"#44000")
        assert encode_block(b"") == b"#10"

    def test_decode_definite(self) -> None:
        assert decode_block(b"#14abcd\n") == b"abcd"
        assert decode_block(b"  #15ab\ncd") == b"ab\ncd"  # newline inside data is data

    def test_decode_indefinite(self) -> None:
        assert decode_block(b"#0hello\n") == b"hello"

    def test_header_length(self) -> None:
        assert block_header_length(b"#3100xxx") == (5, 100)
        assert block_header_length(b"#0") == (2, -1)

    @pytest.mark.parametrize("bad", [b"", b"x", b"14abcd", b"#a", b"#2", b"#2x1"])
    def test_bad_headers(self, bad: bytes) -> None:
        with pytest.raises(ProtocolError):
            decode_block(bad)

    def test_truncated(self) -> None:
        with pytest.raises(ProtocolError, match="truncated"):
            decode_block(b"#210abc")

    def test_trailing_garbage(self) -> None:
        with pytest.raises(ProtocolError, match="after block"):
            decode_block(b"#13abcXYZ\n")

    @given(st.binary(max_size=5000))
    def test_roundtrip(self, data: bytes) -> None:
        assert decode_block(encode_block(data) + b"\n") == data


class TestProgramMessages:
    def test_simple(self) -> None:
        msgs, rest = split_program_messages(b":RUN\n*IDN?\n:STO")
        assert msgs == [b":RUN", b"*IDN?"]
        assert rest == b":STO"

    def test_crlf_and_blank_lines(self) -> None:
        msgs, rest = split_program_messages(b":RUN\r\n\n:STOP\n")
        assert msgs == [b":RUN", b":STOP"]
        assert rest == b""

    def test_block_containing_newlines(self) -> None:
        payload = b"a\nb\nc"
        stream = b":SYST:SET " + encode_block(payload) + b"\n:RUN\n"
        msgs, rest = split_program_messages(stream)
        assert msgs == [b":SYST:SET " + encode_block(payload), b":RUN"]
        assert rest == b""

    def test_incomplete_block_waits(self) -> None:
        msgs, rest = split_program_messages(b":SYST:SET #15ab\n")
        assert msgs == []
        assert rest == b":SYST:SET #15ab\n"

    def test_block_ending_in_cr_is_not_stripped(self) -> None:
        """Regression (found by hypothesis): a CR at the end of block data is payload, not a terminator."""
        msgs, _ = split_program_messages(b":SYST:SET #11\r\n")
        assert msgs == [b":SYST:SET #11\r"]

    def test_quoted_newline_and_hash(self) -> None:
        msgs, _ = split_program_messages(b':CHAN1:LAB "a#1"\n')
        assert msgs == [b':CHAN1:LAB "a#1"']

    @given(
        st.lists(
            st.one_of(st.binary(max_size=60).map(encode_block), st.sampled_from([b":RUN", b"*IDN?", b':X "q;\n"'])),
            min_size=1,
            max_size=8,
        ),
        st.integers(min_value=1, max_value=17),
    )
    def test_arbitrary_chunking(self, parts: list[bytes], chunk: int) -> None:
        """However the TCP stream is cut, the same messages come out."""
        msgs_in = [b":SYST:SET " + p if p.startswith(b"#") else p for p in parts]
        stream = b"".join(m + b"\n" for m in msgs_in)
        out: list[bytes] = []
        buf = b""
        for i in range(0, len(stream), chunk):
            buf += stream[i : i + chunk]
            got, buf = split_program_messages(buf)
            out += got
        assert out == msgs_in
        assert buf == b""


class TestSplitCommands:
    def test_absolute_and_relative(self) -> None:
        assert split_commands(":CHAN1:SCAL 1;OFFS 0;:TIM:SCAL 1E-3") == [
            ":CHAN1:SCAL 1",
            ":CHAN1:OFFS 0",
            ":TIM:SCAL 1E-3",
        ]

    def test_quoted_semicolon(self) -> None:
        assert split_commands(':CHAN1:LAB "a;b";*OPC?') == [':CHAN1:LAB "a;b"', "*OPC?"]

    def test_common_commands(self) -> None:
        assert split_commands("*CLS;*IDN?") == ["*CLS", "*IDN?"]


class TestValues:
    @pytest.mark.parametrize(
        ("value", "text"),
        [
            (1, "1"),
            (True, "1"),
            (False, "0"),
            (0.5, "0.5"),
            (1e-9, "1E-09"),
            (20e9, "20000000000"),
            (-2.5, "-2.5"),
            (123456789.123, "123456789.123"),
        ],
    )
    def test_format_number(self, value: float, text: str) -> None:
        assert format_number(value) == text

    @pytest.mark.parametrize("bad", [float("nan"), float("inf"), -float("inf")])
    def test_format_rejects_nonfinite(self, bad: float) -> None:
        with pytest.raises(ValidationError):
            format_number(bad)

    @given(st.floats(allow_nan=False, allow_infinity=False))
    def test_number_roundtrip(self, v: float) -> None:
        assert math.isclose(parse_number(format_number(v)), v, rel_tol=1e-11, abs_tol=0)

    def test_parse(self) -> None:
        assert parse_number("+1.50000E-03") == 1.5e-3
        assert parse_number('"2"') == 2.0
        assert parse_int("1.0E+3") == 1000
        with pytest.raises(ProtocolError):
            parse_int("1.5")
        with pytest.raises(ProtocolError):
            parse_number("abc")

    @pytest.mark.parametrize(("text", "val"), [("1", True), ("0", False), ("ON", True), ("off", False), ("+1", True)])
    def test_bool(self, text: str, val: bool) -> None:
        assert parse_bool(text) is val

    def test_bool_bad(self) -> None:
        with pytest.raises(ProtocolError):
            parse_bool("2")

    def test_csv_and_quotes(self) -> None:
        assert parse_csv('1,"a,b",  c ') == ["1", '"a,b"', "c"]
        assert unquote_string('"He said ""hi"""') == 'He said "hi"'
        assert unquote_string(quote_string('x"y')) == 'x"y'

    @given(st.text(alphabet=st.characters(min_codepoint=32, max_codepoint=126)))
    def test_quote_roundtrip(self, s: str) -> None:
        assert unquote_string(quote_string(s)) == s

    def test_invalid_measurement(self) -> None:
        assert is_invalid_measurement(9.99999e37)
        assert is_invalid_measurement(float("nan"))
        assert not is_invalid_measurement(5.0)

    def test_short_form(self) -> None:
        assert short_form(":CHANnel<N>:SCALe") == ":CHAN<N>:SCAL"
        assert short_form(":TIMebase:REFerence:PERCent") == ":TIM:REF:PERC"
