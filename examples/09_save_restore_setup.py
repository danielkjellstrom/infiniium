"""Save and restore the scope setup."""

from _common import parser

from infiniium.connection_args import connect_from_args

args = parser(__doc__).parse_args()
args.outdir.mkdir(parents=True, exist_ok=True)
with connect_from_args(args) as scope:
    blob = scope.system.get_setup()
    path = args.outdir / "bench.setup"
    path.write_bytes(blob)
    print(f"Saved {len(blob)} byte setup -> {path}")

    before = scope.timebase.scale
    with scope.preserved_setup():
        scope.timebase.scale = 1e-9
        print(f"inside : {scope.timebase.scale:g} s/div")
    print(f"after  : {scope.timebase.scale:g} s/div (was {before:g})")

    scope.system.set_setup(path.read_bytes())  # restore from the file
    print("Restored setup from file")
