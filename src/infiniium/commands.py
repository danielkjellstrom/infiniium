"""SCPI command catalog and header validation.

Taken from the Infiniium Programmer's Guide (9018-07141, software 6.x). Upper case is
the short form, [...] an optional node, <N> a numeric suffix. Flags: c = command,
q = query. Commands not listed here need validate=False.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

from .errors import UnknownCommandError

# fmt: off
_CATALOG: dict[str, str] = {
    # IEEE 488.2 common
    "*CLS": "c", "*ESE": "cq", "*ESR": "q", "*IDN": "q", "*LRN": "q", "*OPC": "cq",
    "*OPT": "q", "*RCL": "c", "*RST": "c", "*SAV": "c", "*SRE": "cq", "*STB": "q",
    "*TRG": "c", "*TST": "q", "*WAI": "c",

    # root level
    ":ADER": "q", ":AER": "q", ":AUToscale": "c", ":AUToscale:CHANnels": "cq",
    ":AUToscale:PLACement": "cq", ":AUToscale:VERTical": "c", ":BLANk": "c",
    ":CDISplay": "c", ":DIGitize": "c", ":DISable": "c", ":ENABle": "c",
    ":MODel": "q", ":OPEE": "cq", ":OPERegister": "q", ":PDER": "q", ":RSTate": "q",
    ":RUN": "c", ":SERial": "cq", ":SINGle": "c", ":STATus": "q", ":STOP": "c",
    ":TER": "q", ":VIEW": "c",

    # :ACQuire
    ":ACQuire:AVERage": "cq", ":ACQuire[:AVERage]:COUNt": "cq",
    ":ACQuire:BANDwidth": "cq", ":ACQuire:COMPlete": "cq",
    ":ACQuire:HRESolution": "cq", ":ACQuire:INTerpolate": "cq",
    ":ACQuire:MODE": "cq", ":ACQuire:POINts[:ANALog]": "cq",
    ":ACQuire:POINts:AUTO": "cq", ":ACQuire:POINts:DIGital": "q",
    ":ACQuire:SEGMented:COUNt": "cq", ":ACQuire:SEGMented:INDex": "cq",
    ":ACQuire:SEGMented:TTAGs": "cq",
    ":ACQuire:SRATe[:ANALog]": "cq", ":ACQuire:SRATe[:ANALog]:AUTO": "cq",
    ":ACQuire:SRATe:DIGital": "cq", ":ACQuire:SRATe:DIGital:AUTO": "cq",

    # :ANALyze
    ":ANALyze:AEDGes": "cq",

    # :CHANnel<N>
    ":CHANnel<N>:BWLimit": "cq", ":CHANnel<N>:DISPlay": "cq",
    ":CHANnel<N>:INPut": "cq", ":CHANnel<N>:INVert": "cq", ":CHANnel<N>:LABel": "cq",
    ":CHANnel<N>:OFFSet": "cq", ":CHANnel<N>:PROBe": "cq",
    ":CHANnel<N>:PROBe:AUTozero": "c", ":CHANnel<N>:PROBe:EXTernal": "cq",
    ":CHANnel<N>:PROBe:EXTernal:GAIN": "cq", ":CHANnel<N>:PROBe:EXTernal:OFFSet": "cq",
    ":CHANnel<N>:PROBe:EXTernal:UNITs": "cq", ":CHANnel<N>:PROBe:ID": "q",
    ":CHANnel<N>:PROBe:SKEW": "cq", ":CHANnel<N>:RANGe": "cq", ":CHANnel<N>:SCALe": "cq",
    ":CHANnel<N>:UNITs": "cq",

    # :DIGital<N>  (MSO models, N = 0..15)
    ":DIGital<N>:DISPlay": "cq", ":DIGital<N>:LABel": "cq", ":DIGital<N>:THReshold": "cq",
    ":POD<N>:DISPlay": "cq", ":POD<N>:THReshold": "cq",

    # :DISK
    ":DISK:CDIRectory": "c", ":DISK:DELete": "c", ":DISK:DIRectory": "q",
    ":DISK:LOAD": "c", ":DISK:MDIRectory": "c", ":DISK:PWD": "q",
    ":DISK:SAVE:IMAGe": "c", ":DISK:SAVE:SETup": "c", ":DISK:SAVE:WAVeform": "c",

    # :DISPlay
    ":DISPlay:DATA": "q", ":DISPlay:LABel": "cq",

    # :FUNCtion<N>
    ":FUNCtion<N>:ABSolute": "c", ":FUNCtion<N>:ADD": "c", ":FUNCtion<N>:AVERage": "c",
    ":FUNCtion<N>:DIFF": "c", ":FUNCtion<N>:DISPlay": "cq", ":FUNCtion<N>:DIVide": "c",
    ":FUNCtion<N>:FFTMagnitude": "c", ":FUNCtion<N>:INTegrate": "c",
    ":FUNCtion<N>:INVert": "c", ":FUNCtion<N>:MULTiply": "c",
    ":FUNCtion<N>:SUBTract": "c", ":FUNCtion<N>:VERTical": "cq",
    ":FUNCtion<N>:VERTical:OFFSet": "cq", ":FUNCtion<N>:VERTical:RANGe": "cq",
    ":FUNCtion<N>": "q",

    # :MARKer<K> (software 6.30+)
    ":MARKer<N>:COLor": "q", ":MARKer<N>:DELTa": "cq", ":MARKer<N>:ENABle": "cq",
    ":MARKer<N>:NAME": "cq", ":MARKer<N>:SOURce": "cq", ":MARKer<N>:TYPE": "cq",
    ":MARKer<N>:X:POSition": "cq", ":MARKer<N>:Y:POSition": "cq",

    # :MEASure
    ":MEASure:AREA": "cq", ":MEASure:CLEar": "c", ":MEASure:DELTatime": "cq",
    ":MEASure:DUTYcycle": "cq", ":MEASure:FALLtime": "cq", ":MEASure:FREQuency": "cq",
    ":MEASure:NWIDth": "cq", ":MEASure:OVERshoot": "cq", ":MEASure:PERiod": "cq",
    ":MEASure:PREShoot": "cq", ":MEASure:PWIDth": "cq", ":MEASure:RESults": "q",
    ":MEASure:RISetime": "cq", ":MEASure:SCRatch": "c", ":MEASure:SENDvalid": "cq",
    ":MEASure:SOURce": "cq", ":MEASure:STATistics": "cq", ":MEASure:TEDGe": "q",
    ":MEASure:THResholds:ABSolute": "cq", ":MEASure:THResholds:METHod": "cq",
    ":MEASure:THResholds:PERCent": "cq",
    ":MEASure:VAMPlitude": "cq", ":MEASure:VAVerage": "cq", ":MEASure:VBASe": "cq",
    ":MEASure:VMAX": "cq", ":MEASure:VMIN": "cq", ":MEASure:VPP": "cq",
    ":MEASure:VRMS": "cq", ":MEASure:VTIMe": "q", ":MEASure:VTOP": "cq",

    # :SYSTem
    ":SYSTem:DATE": "cq", ":SYSTem:ERRor": "q", ":SYSTem:HEADer": "cq",
    ":SYSTem:LONGform": "cq", ":SYSTem:PRESet": "c",
    ":SYSTem:SETup": "cq", ":SYSTem:TIME": "cq",

    # :TIMebase
    ":TIMebase:POSition": "cq", ":TIMebase:RANGe": "cq", ":TIMebase:REFerence": "cq",
    ":TIMebase:REFerence:PERCent": "cq", ":TIMebase:ROLL:ENABle": "cq",
    ":TIMebase:SCALe": "cq",

    # :TRIGger
    ":TRIGger:AND:ENABle": "cq", ":TRIGger:AND:SOURce": "cq",
    ":TRIGger:EDGE:COUPling": "cq", ":TRIGger:EDGE:SLOPe": "cq",
    ":TRIGger:EDGE:SOURce": "cq",
    ":TRIGger:GLITch:POLarity": "cq", ":TRIGger:GLITch:SOURce": "cq",
    ":TRIGger:GLITch:WIDTh": "cq",
    ":TRIGger:HOLDoff": "cq", ":TRIGger:HOLDoff:MODE": "cq",
    ":TRIGger:HTHReshold": "cq", ":TRIGger:LEVel": "cq", ":TRIGger:LTHReshold": "cq",
    ":TRIGger:MODE": "cq",
    ":TRIGger:PWIDth:DIRection": "cq", ":TRIGger:PWIDth:POLarity": "cq",
    ":TRIGger:PWIDth:SOURce": "cq", ":TRIGger:PWIDth:TPOint": "cq",
    ":TRIGger:PWIDth:WIDTh": "cq",
    ":TRIGger:SWEep": "cq",

    # :WAVeform
    ":WAVeform:BYTeorder": "cq", ":WAVeform:COMPlete": "q", ":WAVeform:COUNt": "q",
    ":WAVeform:COUPling": "q", ":WAVeform:DATA": "q", ":WAVeform:FORMat": "cq",
    ":WAVeform:POINts": "q", ":WAVeform:PREamble": "q",
    ":WAVeform:SEGMented:ALL": "cq", ":WAVeform:SEGMented:COUNt": "q",
    ":WAVeform:SEGMented:TTAG": "q",
    ":WAVeform:SOURce": "cq", ":WAVeform:STReaming": "cq", ":WAVeform:TYPE": "q",
    ":WAVeform:VIEW": "cq", ":WAVeform:XINCrement": "q", ":WAVeform:XORigin": "q",
    ":WAVeform:XUNits": "q", ":WAVeform:YINCrement": "q", ":WAVeform:YORigin": "q",
    ":WAVeform:YUNits": "q",

    # :WMEMory<N>
    ":WMEMory<N>:DISPlay": "cq", ":WMEMory<N>:SAVE": "c",
}
# fmt: on


@dataclass(frozen=True)
class CatalogEntry:
    pattern: str
    command: bool
    query: bool
    regex: re.Pattern[str]


_NODE_RE = re.compile(r"^(\*?[A-Z]+)([a-z]*)(<N>)?$")


def _node_regex(node: str) -> str:
    m = _NODE_RE.match(node)
    if not m:
        raise ValueError(f"Bad catalog node {node!r}")
    short, rest, suffix = m.groups()
    body = re.escape(short)
    if rest:
        body += "(?:" + re.escape(rest.upper()) + ")?"
    if suffix:
        body += r"\d+"
    return body


def _compile(pattern: str) -> re.Pattern[str]:
    if pattern.startswith("*"):
        return re.compile("^" + re.escape(pattern) + "$")
    # Tokenise into required nodes and [:optional:nodes]
    out = ""
    i = 0
    while i < len(pattern):
        if pattern[i] == "[":
            j = pattern.index("]", i)
            inner = pattern[i + 1 : j]
            nodes = [n for n in inner.split(":") if n]
            out += "(?:" + "".join(":" + _node_regex(n) for n in nodes) + ")?"
            i = j + 1
        elif pattern[i] == ":":
            j = i + 1
            while j < len(pattern) and pattern[j] not in ":[":
                j += 1
            out += ":" + _node_regex(pattern[i + 1 : j])
            i = j
        else:
            raise ValueError(f"Bad catalog pattern {pattern!r}")
    return re.compile("^" + out + "$")


@lru_cache(maxsize=1)
def catalog() -> tuple[CatalogEntry, ...]:
    return tuple(CatalogEntry(p, "c" in flags, "q" in flags, _compile(p)) for p, flags in _CATALOG.items())


def header_of(command: str) -> str:
    """Return the header of a command string (text before the first whitespace)."""
    return command.strip().split(None, 1)[0] if command.strip() else ""


@lru_cache(maxsize=4096)
def lookup(header: str) -> CatalogEntry | None:
    """Find the catalog entry matching ``header`` (case-insensitive, ``?`` stripped)."""
    h = header.upper().rstrip("?")
    if h and h[0] not in ":*":
        h = ":" + h
    for entry in catalog():
        if entry.regex.match(h):
            return entry
    return None


def validate(command: str) -> CatalogEntry:
    """Raise UnknownCommandError if ``command``'s header is not a known command/query form."""
    header = header_of(command)
    is_query = header.endswith("?")
    entry = lookup(header)
    if entry is None:
        raise UnknownCommandError(
            f"{header!r} is not in the command catalog. Check the spelling against the "
            "Programmer's Guide, add it to infiniium/commands.py, or pass validate=False."
        )
    if is_query and not entry.query:
        raise UnknownCommandError(f"{entry.pattern} has no query form (sent {header!r})")
    if not is_query and not entry.command:
        raise UnknownCommandError(f"{entry.pattern} is query-only (sent {header!r} without '?')")
    return entry


def patterns() -> list[str]:
    return list(_CATALOG)
