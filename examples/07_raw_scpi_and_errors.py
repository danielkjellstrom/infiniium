"""Raw SCPI and error handling."""

from _common import parser

from infiniium import InstrumentError, UnknownCommandError
from infiniium.connection_args import connect_from_args

args = parser(__doc__).parse_args()
with connect_from_args(args) as scope:
    # Any catalogued command can be sent directly
    scope.write(":TIMebase:SCALe 1E-6")
    print("timebase:", scope.query(":TIMebase:SCALe?"))

    # A typo is caught before anything is sent
    try:
        scope.write(":TIMebase:SCLE 1E-6")
    except UnknownCommandError as exc:
        print("caught locally:", exc)

    # bypass the catalog; the scope's error queue still catches it
    try:
        scope.write(":TIMebase:SCLE 1E-6", validate=False)
    except InstrumentError as exc:
        print("scope said:", exc.errors)

    # Out-of-range value: the scope rejects it and we raise
    try:
        scope.write(":ACQuire:SRATe:ANALog 1E15")
    except InstrumentError as exc:
        print("scope said:", exc.errors)

    print("last commands sent:", list(scope.history)[-4:])
