"""Single capture of CH1/CH2, saved as CSV (and PNG if matplotlib is installed)."""

from _common import parser

from infiniium.connection_args import connect_from_args

p = parser(__doc__)
p.add_argument("--trigger-timeout", type=float, default=10.0, help="Seconds to wait for a trigger.")
args = p.parse_args()
args.outdir.mkdir(parents=True, exist_ok=True)

with connect_from_args(args) as scope, scope.preserved_setup():
    scope.ch1.setup(scale=1.0, offset=2.5)
    scope.ch2.setup(scale=0.5, offset=1.5)
    scope.timebase.setup(scale=20e-6, reference="LEFT", position=-10e-6)
    scope.trigger.edge(source=1, level=1.0)

    waves = scope.capture([1, 2], timeout=args.trigger_timeout, force_trigger_after=2.0)
    for name, wf in waves.items():
        path = wf.to_csv(args.outdir / f"{name}.csv")
        print(
            f"{name}: {len(wf)} points, dt={wf.dt:.3g} s, min={wf.y.min():.4g} max={wf.y.max():.4g} "
            f"{wf.units} -> {path}"
        )

    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        print("matplotlib not installed; skipping plot (pip install infiniium[plot])")
    else:
        fig, axes = plt.subplots(len(waves), 1, sharex=True, figsize=(8, 5))
        for ax, (name, wf) in zip(axes, waves.items(), strict=True):
            ax.plot(wf.t * 1e6, wf.y, lw=0.8)
            ax.set_ylabel(f"{name} [{wf.units}]")
            ax.grid(True, alpha=0.3)
        axes[-1].set_xlabel("time [us]")
        fig.tight_layout()
        fig.savefig(args.outdir / "capture.png", dpi=120)
        print(f"plot -> {args.outdir / 'capture.png'}")
