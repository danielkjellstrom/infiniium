"""Skeleton for a bench test: configure, capture, check limits, write results."""

from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass

from _common import parser

from infiniium import Infiniium, Waveform
from infiniium.connection_args import connect_from_args


@dataclass
class Limit:
    name: str
    value: float
    low: float
    high: float
    unit: str

    @property
    def passed(self) -> bool:
        return not math.isnan(self.value) and self.low <= self.value <= self.high


def configure(scope: Infiniium) -> None:
    scope.ch1.setup(scale=1.0, offset=2.5, label="VOUT")
    scope.timebase.setup(scale=20e-6, reference="LEFT", position=-10e-6)
    scope.acquire.setup(sample_rate=1e9)
    scope.trigger.edge(1, level=1.0, slope="POSitive")


def evaluate(scope: Infiniium, wf: Waveform) -> list[Limit]:
    return [
        Limit("rise_time", scope.measure.rise_time(1), 10e-6, 100e-6, "s"),
        Limit("v_final", float(wf.window(t_start=wf.t[-1] - 10e-6).y.mean()), 4.75, 5.25, "V"),
        Limit("v_max", float(wf.y.max()), 0.0, 5.5, "V"),
    ]


def main() -> int:
    args = parser(__doc__).parse_args()
    args.outdir.mkdir(parents=True, exist_ok=True)
    with connect_from_args(args) as scope, scope.preserved_setup():
        configure(scope)
        wf = scope.capture(1, timeout=10, force_trigger_after=2.0)
        assert isinstance(wf, Waveform)
        limits = evaluate(scope, wf)
        wf.save_npz(args.outdir / "chan1.npz")
        scope.screenshot(str(args.outdir / "screen.png"))

    for lim in limits:
        print(
            f"{'PASS' if lim.passed else 'FAIL'}  {lim.name:10s} {lim.value:.4g} {lim.unit} "
            f"(limits {lim.low:g}..{lim.high:g})"
        )
    ok = all(lim.passed for lim in limits)
    (args.outdir / "result.json").write_text(
        json.dumps({"passed": ok, "limits": [asdict(lim) | {"passed": lim.passed} for lim in limits]}, indent=2)
    )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
