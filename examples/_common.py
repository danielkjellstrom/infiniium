"""Shared argument parser for the examples."""

from __future__ import annotations

import argparse
from pathlib import Path

from infiniium.connection_args import add_connection_args


def parser(description: str) -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=description)
    add_connection_args(p)
    p.add_argument("--outdir", default=".", type=Path, help="Where to write output files (default: current dir).")
    return p
