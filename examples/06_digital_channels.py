"""Digital channels: thresholds, capture, per-bit stats."""

from _common import parser

from infiniium.connection_args import connect_from_args

args = parser(__doc__).parse_args()
with connect_from_args(args) as scope, scope.preserved_setup():
    if scope.info.digital_channels == 0:
        raise SystemExit(f"{scope.idn.model} has no digital channels")
    scope.enable_digital()
    for n in range(8):
        d = scope.digital(n)
        d.threshold = "CMOS33"
        d.label = f"D{n}"
    scope.trigger.edge("DIGital0", slope="POSitive", sweep="AUTO")
    scope.digitize()

    t, bits = scope.waveform.fetch_digital("POD1")
    print(f"{bits.size} samples, dt={t[1] - t[0]:.3g} s")
    for n in range(8):
        line = (bits >> n) & 1
        edges = int((line[1:] != line[:-1]).sum())
        print(f"D{n}: high {100 * line.mean():5.1f} % of the time, {edges} edges")
    scope.enable_digital(False)
