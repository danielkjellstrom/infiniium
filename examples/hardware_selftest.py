"""Run tests/hardware against a scope.

python hardware_selftest.py -r USB
"""

import sys
from pathlib import Path

import pytest
from _common import parser

args = parser(__doc__).parse_args()
if args.sim:
    raise SystemExit("The hardware self-test needs a real scope: give --resource")
tests = Path(__file__).resolve().parent.parent / "tests" / "hardware"
argv = [str(tests), "-v", "-m", "hardware", f"--resource={args.resource or 'USB'}"]
if args.backend:
    argv.append(f"--backend={args.backend}")
sys.exit(pytest.main(argv))
