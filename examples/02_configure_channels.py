"""Configure channels, timebase, trigger and acquisition, then read back."""

from _common import parser

from infiniium.connection_args import connect_from_args

args = parser(__doc__).parse_args()
with connect_from_args(args) as scope:
    scope.default_setup()

    # Channel 1: a 10:1 passive probe on a 5 V rail, 20 MHz bandwidth limit
    scope.ch1.setup(probe=10, scale=1.0, offset=2.5, input="DC", bandwidth_limit=20e6, label="VBUS")
    # Channel 2: current, e.g. a sense amplifier that outputs 1 V per A -> show amps
    scope.ch2.setup(scale=0.1, offset=0.3, label="IBUS")
    scope.ch2.configure_external_probe(gain=1.0, units="AMPere")

    scope.timebase.setup(scale=50e-6, reference="LEFT", position=0)
    scope.trigger.edge(source=1, level=2.0, slope="POSitive")
    scope.acquire.setup(sample_rate=1e9, points="AUTO")

    for ch in (scope.ch1, scope.ch2):
        print(
            f"{ch.name}: {ch.scale:g}/div offset {ch.offset:g} input {ch.input} "
            f"probe {ch.probe} BW limit {ch.bandwidth_limit:g} Hz label {ch.label!r}"
        )
    tb = scope.timebase
    print(f"Timebase: {tb.scale:g} s/div, position {tb.position:g} s, reference {tb.reference}")
    print(
        f"Trigger : {scope.trigger.mode} on {scope.trigger.edge_source} {scope.trigger.edge_slope} "
        f"at {scope.trigger.level(1):g} V, sweep {scope.trigger.sweep}"
    )
    print(f"Acquire : {scope.acquire.sample_rate:g} Sa/s, mode {scope.acquire.mode}")
