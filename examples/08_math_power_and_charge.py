"""Power (V*I) and charge (integral of I)."""

from _common import parser

from infiniium import Waveform
from infiniium.connection_args import connect_from_args

args = parser(__doc__).parse_args()
with connect_from_args(args) as scope, scope.preserved_setup():
    scope.ch1.setup(scale=1.0, offset=2.5, label="V")
    scope.ch2.setup(scale=0.5, offset=1.5, label="I")
    scope.timebase.setup(scale=20e-6, reference="LEFT", position=0)
    scope.trigger.edge(1, level=1.0, sweep="AUTO")

    scope.function(1).multiply(1, 2)  # instantaneous power
    scope.function(2).integrate(2)  # charge
    scope.digitize()

    power = scope.waveform.fetch("FUNC1")
    current = scope.waveform.fetch(2)
    assert isinstance(power, Waveform) and isinstance(current, Waveform)
    print(f"Peak power (scope FUNC1)   : {power.y.max():.4g}")
    print(f"Charge  (Python integral)  : {current.integral() * 1e6:.4g} uC")
    print(f"Charge  (scope AREA meas.) : {scope.measure.area(2) * 1e6:.4g} uC")
