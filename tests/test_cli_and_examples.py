from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from infiniium.cli import main

EXAMPLES = sorted((Path(__file__).parent.parent / "examples").glob("[0-9]*.py"))


def test_cli_idn(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["idn", "--sim"]) == 0
    out = capsys.readouterr().out
    assert "MSOS804A" in out and "16 digital" in out and "8 GHz" in out


def test_cli_scpi(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["scpi", "--sim", ":TIMebase:SCALe 1e-6", ":TIMebase:SCALe?"]) == 0
    assert capsys.readouterr().out.strip() == "1.00000E-06"


def test_cli_scpi_typo(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["scpi", "--sim", ":TIMebase:SCLE 1"]) == 2
    assert "not in the command catalog" in capsys.readouterr().err


def test_cli_screenshot(tmp_path: Path) -> None:
    out = tmp_path / "s.png"
    assert main(["screenshot", "--sim", "-o", str(out)]) == 0
    assert out.read_bytes()[:4] == b"\x89PNG"


def test_examples_found() -> None:
    assert len(EXAMPLES) >= 6


@pytest.mark.parametrize("script", EXAMPLES, ids=[p.name for p in EXAMPLES])
def test_example_runs_on_simulator(script: Path, tmp_path: Path) -> None:
    proc = subprocess.run(
        [sys.executable, str(script), "--sim", "--outdir", str(tmp_path)],
        capture_output=True,
        text=True,
        timeout=120,
        cwd=tmp_path,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
