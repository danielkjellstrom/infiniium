"""Print instrument identity.

python 01_identify.py --sim
python 01_identify.py -r USB
python 01_identify.py -r 192.168.1.50
python 01_identify.py -r TCPIP0::192.168.1.50::hislip0::INSTR
"""

from _common import parser

from infiniium.connection_args import connect_from_args

args = parser(__doc__).parse_args()
with connect_from_args(args) as scope:
    idn = scope.idn
    print(f"Model     : {idn.model}")
    print(f"Serial    : {idn.serial}")
    print(f"Firmware  : {idn.firmware}")
    print(f"Interface : {scope.transport.interface} ({scope.transport.resource})")
    print(f"Channels  : {scope.info.analog_channels} analog, {scope.info.digital_channels} digital")
    print(f"Options   : {', '.join(scope.options) or '-'}")
    print(f"Run state : {scope.run_state}")
    print(f"Errors    : {scope.read_errors() or 'none'}")
