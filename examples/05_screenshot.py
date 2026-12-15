"""Save a screenshot."""

from _common import parser

from infiniium.connection_args import connect_from_args

args = parser(__doc__).parse_args()
args.outdir.mkdir(parents=True, exist_ok=True)
with connect_from_args(args) as scope:
    out = args.outdir / "screenshot.png"
    data = scope.screenshot(str(out))
    print(f"{len(data)} bytes -> {out}")
