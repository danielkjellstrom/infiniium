"""Command-line entry point."""

from __future__ import annotations

import argparse
import sys
import time

from . import __version__
from .connection_args import add_connection_args, connect_from_args
from .errors import InfiniiumError


def _cmd_find(args: argparse.Namespace) -> int:
    from .discovery import find_instruments

    found = find_instruments(backend=args.backend)
    if not found:
        print("No Infiniium found through VISA. For LAN, connect by IP: infiniium idn -r 192.168.1.50")
        return 1
    for f in found:
        print(f"{f.interface:7s} {f.resource}  {f.idn or ''}")
    return 0


def _cmd_idn(args: argparse.Namespace) -> int:
    with connect_from_args(args) as scope:
        i = scope.idn
        print(f"{i.manufacturer} {i.model}  serial {i.serial}  firmware {i.firmware}")
        print(f"interface {scope.transport.interface}  resource {scope.transport.resource}")
        info = scope.info
        bw = f"{info.bandwidth_hz / 1e9:g} GHz" if info.bandwidth_hz else "?"
        print(f"{info.analog_channels} analog + {info.digital_channels} digital channels, {bw}")
    return 0


def _cmd_scpi(args: argparse.Namespace) -> int:
    with connect_from_args(args) as scope:
        for cmd in args.commands:
            if cmd.split()[0].endswith("?"):
                print(scope.query(cmd, validate=not args.no_validate))
            else:
                scope.write(cmd, validate=not args.no_validate)
    return 0


def _cmd_screenshot(args: argparse.Namespace) -> int:
    with connect_from_args(args) as scope:
        data = scope.screenshot(args.output)
    print(f"Saved {len(data)} bytes to {args.output}")
    return 0


def _cmd_sim_server(args: argparse.Namespace) -> int:
    from .sim import SimServer

    srv = SimServer(args.host, args.port).start()
    print(f"Simulated MSOS804A listening on {args.host}:{srv.port} (Ctrl+C to stop)")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        srv.stop()
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="infiniium", description="Keysight Infiniium S-Series control")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("find", help="List Infiniium scopes visible to VISA")
    s.add_argument("--backend", default=None)
    s.set_defaults(fn=_cmd_find)

    s = add_connection_args(sub.add_parser("idn", help="Connect and print identity"))
    s.set_defaults(fn=_cmd_idn)

    s = add_connection_args(sub.add_parser("scpi", help="Send SCPI commands/queries"))
    s.add_argument("commands", nargs="+", help="e.g. ':TIMebase:SCALe 1e-6' ':TIMebase:SCALe?'")
    s.add_argument("--no-validate", action="store_true", help="Allow commands not in the catalog")
    s.set_defaults(fn=_cmd_scpi)

    s = add_connection_args(sub.add_parser("screenshot", help="Save a PNG of the screen"))
    s.add_argument("-o", "--output", default="screenshot.png")
    s.set_defaults(fn=_cmd_screenshot)

    s = sub.add_parser("sim-server", help="Run the simulator as a TCP SCPI server")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=5025)
    s.set_defaults(fn=_cmd_sim_server)

    args = p.parse_args(argv)
    try:
        return int(args.fn(args))
    except InfiniiumError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
