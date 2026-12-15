# infiniium

Python driver for Keysight Infiniium S-Series scopes, used here with an MSOS804A. Talks to the scope over USB or LAN and includes a simulator for running scripts and tests without hardware.

```python
from infiniium import Infiniium

with Infiniium.connect("TCPIP0::192.168.1.50::hislip0::INSTR") as scope:
    scope.ch1.setup(scale=1.0, offset=2.5, label="VBUS")
    scope.timebase.setup(scale=20e-6, reference="LEFT")
    scope.trigger.edge(source=1, level=2.5)
    wf = scope.capture(1)
    print(wf.y.max(), wf.units)
```

## Install

```
pip install -r requirements.txt
pip install -e .
```

For development: `pip install -r requirements-dev.txt`.

On Windows, install Keysight IO Libraries Suite; it handles both USB and LAN. On Linux/macOS, pyvisa-py works without a vendor VISA. For USB on Linux, add a udev rule such as

```
SUBSYSTEM=="usb", ATTR{idVendor}=="2a8d", MODE="0666"
```

and unload the kernel `usbtmc` driver if it grabs the scope first.

Enable the remote interfaces you want on the scope (SCPI server setup in the Infiniium app).

## Connecting

| Interface | resource |
|---|---|
| LAN, raw socket (no VISA needed) | `192.168.1.50` |
| LAN, HiSLIP | `TCPIP0::192.168.1.50::hislip0::INSTR` |
| LAN, VXI-11 | `TCPIP0::192.168.1.50::inst0::INSTR` |
| USB, first scope found | `USB` |
| USB, specific | `USB0::0x2A8D::...::INSTR` |
| Simulator | `SIM` |

`infiniium find` lists what VISA can see. Pass `backend="@py"` to force pyvisa-py. Scripts read `INFINIIUM_RESOURCE` if no `-r` is given.

## Overview

- `scope.ch1`..`ch4`: scale, offset, input (DC/DC50/AC), BW limit, probe, external probe gain/units, label
- `scope.digital(n)`, `scope.enable_digital()`: D0-D15, thresholds
- `scope.timebase`, `scope.trigger` (edge, glitch, pulse width), `scope.acquire`
- `scope.waveform.fetch()`: WORD/BYTE/ASCII, chunked for long records; `fetch_digital()` for pods
- `scope.measure`: the usual voltage/time measurements, statistics, thresholds
- `scope.function(n)`: math (add, multiply, integrate, FFT, ...)
- `scope.capture()`, `single()`, `wait_for_acquisition()`, `digitize()`
- `scope.preserved_setup()`: restores the full setup when the block exits
- `scope.screenshot()`, `scope.disk`, `scope.system`
- `scope.write()` / `scope.query()` for anything else

`Waveform` has `t`, `y`, `units`, `dt`, `window()`, `integral()`, `to_csv()`, `save_npz()`.

Measurements the scope can't make (`9.99999E+37`) are returned as NaN.

## Command catalog

Every command is checked against `src/infiniium/commands.py` before it is sent, so typos fail locally. After each write the scope's error queue is read and an `InstrumentError` is raised if the command was rejected. To use a command that isn't in the catalog, add it (with `c`, `q` or `cq`) or pass `validate=False`.

## Examples

Each script takes `--sim` or `-r <resource>`, and `--outdir`.

```
python examples/01_identify.py --sim
python examples/03_capture_waveform.py -r 192.168.1.50 --outdir out
```

`10_test_case_skeleton.py` is the starting point for bench test cases.

CLI: `infiniium idn`, `infiniium scpi ":TIMebase:SCALe?"`, `infiniium screenshot -o shot.png`, `infiniium sim-server`.

## Tests

```
pytest                                  # simulator only
pytest -m hardware --resource USB       # against the scope
ruff check src tests examples
mypy
```

- `test_subsystems.py` pins the exact SCPI each call sends.
- `test_commands.py` checks the catalog.
- `test_transport.py` runs the stack over TCP and through pyvisa-py against the simulator.
- The examples are run as tests.
- `tests/hardware` restores the scope setup after every test. Run it after touching the catalog, transports or waveform code.

CI runs on Windows, Linux and macOS (`.github/workflows/ci.yml`). The hardware job needs a self-hosted runner labelled `scope`.

Code that uses the driver can be unit tested with `infiniium.testing.simulated_scope()`, which returns a scope on the simulator and a recorder of the commands sent.
