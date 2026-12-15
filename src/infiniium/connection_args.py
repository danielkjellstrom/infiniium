"""argparse helpers: --resource / --sim / --backend / --timeout."""

from __future__ import annotations

import argparse
import logging
import os

from .scope import Infiniium

ENV_VAR = "INFINIIUM_RESOURCE"


def add_connection_args(parser: argparse.ArgumentParser) -> argparse.ArgumentParser:
    g = parser.add_argument_group("connection")
    g.add_argument(
        "-r",
        "--resource",
        default=os.environ.get(ENV_VAR),
        help=f"USB | VISA string | IP/hostname[:port] | SIM. Default: ${ENV_VAR}, else USB.",
    )
    g.add_argument("--sim", action="store_true", help="Use the built-in simulator (no hardware).")
    g.add_argument("--backend", default=None, help="VISA backend, e.g. '@py' for pyvisa-py.")
    g.add_argument("--timeout", type=float, default=10.0, help="I/O timeout in seconds (default 10).")
    g.add_argument("-v", "--verbose", action="count", default=0, help="-v: info, -vv: log every SCPI line.")
    return parser


def connect_from_args(args: argparse.Namespace) -> Infiniium:
    level = logging.WARNING - 10 * min(int(getattr(args, "verbose", 0)), 2)
    logging.basicConfig(level=level, format="%(levelname)s %(name)s: %(message)s")
    resource = "SIM" if getattr(args, "sim", False) else (args.resource or "USB")
    return Infiniium.connect(resource, timeout=args.timeout, backend=args.backend)
