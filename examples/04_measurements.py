"""Scope measurements and statistics."""

import numpy as np
from _common import parser

from infiniium.connection_args import connect_from_args

args = parser(__doc__).parse_args()
with connect_from_args(args) as scope, scope.preserved_setup():
    scope.ch1.setup(scale=1.0, offset=2.5)
    scope.ch3.setup(scale=0.25, offset=0)
    scope.timebase.setup(scale=2e-6, reference="CENTer")
    scope.trigger.edge(3, level=0.0, sweep="AUTO")
    scope.digitize(1, 3)

    m = scope.measure
    print(f"CHAN3 frequency : {m.frequency(3):.6g} Hz")
    print(f"CHAN3 Vpp       : {m.vpp(3):.4g} V")
    print(f"CHAN3 Vrms (AC) : {m.vrms(3, coupling='AC'):.4g} V")
    print(f"CHAN1 Vavg      : {m.vavg(1):.4g} V")
    print(f"CHAN1 frequency : {m.frequency(1)}  (NaN = scope could not measure)")

    # Install measurements on screen and read all statistics at once
    m.clear()
    m.statistics = "ON"
    m.add("FREQuency", 3)
    m.add("VPP", 3)
    for r in m.results():
        print(r)

    wf = scope.waveform.fetch(3)
    print(f"From waveform   : Vpp={np.nanmax(wf.y) - np.nanmin(wf.y):.4g} V over {len(wf)} points")
