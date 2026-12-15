from __future__ import annotations

import socket
import threading
from collections.abc import Iterator

import numpy as np
import pytest

from infiniium import ConnectionError, Infiniium, ProtocolError, TimeoutError, ValidationError
from infiniium.ieee488 import encode_block
from infiniium.sim import SimServer
from infiniium.transport import SimTransport, SocketTransport, VisaTransport, _interface_from_resource, open_transport


class TestSocket:
    def test_full_stack(self, socket_scope: Infiniium) -> None:
        assert socket_scope.idn.model == "MSOS804A"
        assert socket_scope.transport.interface == "SOCKET"
        socket_scope.ch1.scale = 0.5
        assert socket_scope.ch1.scale == 0.5
        wf = socket_scope.capture(1)
        assert len(wf) == 10000  # type: ignore[arg-type]

    def test_large_block(self, sim_server: SimServer) -> None:
        sim_server.instrument.max_points = 2_000_000
        with Infiniium.connect(f"127.0.0.1:{sim_server.port}") as s:
            s.acquire.points = 2_000_000
            s.digitize()
            w = s.waveform.fetch(3, chunk_points=None)
            assert len(w) == 2_000_000
            c = s.waveform.fetch(3, chunk_points=700_000)
            assert np.array_equal(w.y, c.y)

    def test_setup_roundtrip_with_binary_block(self, socket_scope: Infiniium) -> None:
        socket_scope.ch2.scale = 2.0
        with socket_scope.preserved_setup():
            socket_scope.ch2.scale = 0.01
        assert socket_scope.ch2.scale == 2.0

    def test_screenshot_png(self, socket_scope: Infiniium) -> None:
        assert socket_scope.screenshot()[:8] == b"\x89PNG\r\n\x1a\n"

    def test_errors_over_socket(self, socket_scope: Infiniium) -> None:
        from infiniium import InstrumentError

        with pytest.raises(InstrumentError):
            socket_scope.write(":BOGUS 1", validate=False)

    def test_connection_refused(self) -> None:
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()
        with pytest.raises(ConnectionError):
            SocketTransport("127.0.0.1", port, timeout=1)

    def test_read_timeout(self, sim_server: SimServer) -> None:
        t = SocketTransport("127.0.0.1", sim_server.port, timeout=0.2)
        t.write(":RUN")
        with pytest.raises(TimeoutError):
            t.read()
        t.close()


@pytest.fixture
def scripted_server() -> Iterator[tuple[int, list[bytes]]]:
    """A server that answers every line with the next scripted reply, dribbled 3 bytes at a time."""
    replies: list[bytes] = []
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    port = srv.getsockname()[1]

    def run() -> None:
        conn, _ = srv.accept()
        buf = b""
        while True:
            data = conn.recv(4096)
            if not data:
                break
            buf += data
            while b"\n" in buf:
                _, buf = buf.split(b"\n", 1)
                if replies:
                    r = replies.pop(0)
                    for i in range(0, len(r), 3):
                        conn.sendall(r[i : i + 3])
        conn.close()

    th = threading.Thread(target=run, daemon=True)
    th.start()
    yield port, replies
    srv.close()


class TestSocketFraming:
    def test_fragmented_block_and_text(self, scripted_server: tuple[int, list[bytes]]) -> None:
        port, replies = scripted_server
        payload = bytes(range(256)) * 4 + b"\n\n"
        replies += [encode_block(payload) + b"\n", b"hello\n", b"#0indef\n", b"  #13abc\n"]
        t = SocketTransport("127.0.0.1", port, timeout=2)
        assert t.query_block("A?") == payload
        assert t.query("B?") == "hello"
        assert t.query_block("C?") == b"indef"
        assert t.query_block("D?") == b"abc"
        t.close()

    def test_non_block_answer(self, scripted_server: tuple[int, list[bytes]]) -> None:
        port, replies = scripted_server
        replies.append(b"-113,oops\n")
        t = SocketTransport("127.0.0.1", port, timeout=2)
        with pytest.raises(ProtocolError):
            t.query_block("X?")
        t.close()


pyvisa = pytest.importorskip("pyvisa")


class TestVisa:
    """VisaTransport through pyvisa-py's SOCKET support, against the simulator."""

    @pytest.fixture
    def visa_scope(self, sim_server: SimServer) -> Iterator[Infiniium]:
        pytest.importorskip("pyvisa_py")
        s = Infiniium.connect(f"TCPIP0::127.0.0.1::{sim_server.port}::SOCKET", backend="@py", timeout=5)
        yield s
        s.close()

    def test_full_stack(self, visa_scope: Infiniium) -> None:
        assert visa_scope.transport.interface == "SOCKET"
        assert isinstance(visa_scope.transport, VisaTransport)
        visa_scope.ch1.offset = 1.5
        assert visa_scope.ch1.offset == 1.5
        wf = visa_scope.capture(3)
        assert len(wf) == 10000  # type: ignore[arg-type]

    def test_block_write(self, visa_scope: Infiniium) -> None:
        visa_scope.ch1.scale = 3.0
        with visa_scope.preserved_setup():
            visa_scope.ch1.scale = 0.3
        assert visa_scope.ch1.scale == 3.0

    def test_timeout_mapping(self, visa_scope: Infiniium) -> None:
        visa_scope.timeout = 0.2
        with pytest.raises(TimeoutError):
            visa_scope.transport.read()

    def test_bad_resource(self) -> None:
        pytest.importorskip("pyvisa_py")
        # pyvisa-py connects lazily, so the failure shows up on first I/O
        with pytest.raises(ConnectionError):
            Infiniium.connect("TCPIP0::127.0.0.1::1::SOCKET", backend="@py", timeout=0.5)


@pytest.mark.parametrize(
    ("resource", "iface"),
    [
        ("USB0::0x2A8D::0x900A::MY1::0::INSTR", "USB"),
        ("TCPIP0::1.2.3.4::hislip0::INSTR", "HISLIP"),
        ("TCPIP0::1.2.3.4::inst0::INSTR", "VXI11"),
        ("TCPIP::1.2.3.4::5025::SOCKET", "SOCKET"),
        ("GPIB0::7::INSTR", "GPIB"),
        ("ASRL1::INSTR", "VISA"),
    ],
)
def test_interface_detection(resource: str, iface: str) -> None:
    assert _interface_from_resource(resource) == iface


class TestOpenTransport:
    def test_sim(self) -> None:
        assert isinstance(open_transport("sim"), SimTransport)

    def test_host_port(self, sim_server: SimServer) -> None:
        t = open_transport(f"localhost:{sim_server.port}")
        assert isinstance(t, SocketTransport) and t.port == sim_server.port
        t.close()

    def test_visa_routing(self, monkeypatch: pytest.MonkeyPatch) -> None:
        seen = {}

        class Fake:
            def __init__(self, resource: str, **kw: object) -> None:
                seen["r"] = resource

        monkeypatch.setattr("infiniium.transport.VisaTransport", Fake)
        open_transport("TCPIP0::10.0.0.2::hislip0::INSTR")
        assert seen["r"] == "TCPIP0::10.0.0.2::hislip0::INSTR"

    def test_usb_autodetect(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from infiniium.discovery import FoundInstrument

        monkeypatch.setattr(
            "infiniium.discovery.find_instruments",
            lambda backend=None: [
                FoundInstrument("TCPIP0::x::inst0::INSTR", "VXI11"),
                FoundInstrument("USB0::0x2A8D::0x900A::MY1::0::INSTR", "USB"),
            ],
        )
        seen = {}

        class Fake:
            def __init__(self, resource: str, **kw: object) -> None:
                seen["r"] = resource

        monkeypatch.setattr("infiniium.transport.VisaTransport", Fake)
        open_transport("USB")
        assert seen["r"].startswith("USB0::0x2A8D")

    def test_usb_none_found(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr("infiniium.discovery.find_instruments", lambda backend=None: [])
        with pytest.raises(ConnectionError, match="USB DEVICE"):
            open_transport("USB")

    def test_garbage(self) -> None:
        with pytest.raises(ValidationError):
            open_transport("not a resource!")


def test_discovery_vendor_filter() -> None:
    from infiniium.discovery import FoundInstrument, _is_keysight_usb

    assert _is_keysight_usb("USB0::0x2A8D::0x900A::MY1::0::INSTR")
    assert _is_keysight_usb("USB0::2391::0x900A::MY1::0::INSTR")  # 0x0957 in decimal
    assert not _is_keysight_usb("USB0::0x0699::0x0401::C1::INSTR")  # Tektronix
    assert FoundInstrument("x", "USB", "KEYSIGHT TECHNOLOGIES,MSOS804A,MY1,6.72").model == "MSOS804A"


class _FakeInst:
    def __init__(self, idn: str | None) -> None:
        self.idn = idn
        self.timeout = 0
        self.read_termination = self.write_termination = ""

    def query(self, cmd: str) -> str:
        if self.idn is None:
            raise OSError("no answer")
        return self.idn

    def close(self) -> None:
        pass


class _FakeRM:
    resources = {
        "USB0::0x2A8D::0x900A::MY1::0::INSTR": "KEYSIGHT TECHNOLOGIES,MSOS804A,MY1,06.72",
        "USB0::0x2A8D::0x1234::MY2::0::INSTR": "KEYSIGHT TECHNOLOGIES,34465A,MY2,1.0",  # a DMM
        "USB0::0x0699::0x0401::C1::INSTR": "TEKTRONIX,MSO54,C1,1",
        "TCPIP0::10.0.0.5::hislip0::INSTR": "KEYSIGHT TECHNOLOGIES,DSOS254A,MY3,06.72",
        "TCPIP0::10.0.0.6::inst0::INSTR": None,  # offline
        "ASRL1::INSTR": "whatever",
    }

    def __init__(self, backend: str | None = None) -> None:
        pass

    def list_resources(self, query: str) -> tuple[str, ...]:
        return tuple(self.resources)

    def open_resource(self, res: str) -> _FakeInst:
        return _FakeInst(self.resources[res])


def test_find_instruments_filters(monkeypatch: pytest.MonkeyPatch) -> None:
    from infiniium.discovery import find_instruments

    monkeypatch.setattr(pyvisa, "ResourceManager", _FakeRM)
    found = find_instruments()
    assert [(f.interface, f.model) for f in found] == [("USB", "MSOS804A"), ("HISLIP", "DSOS254A")]
    unidentified = find_instruments(identify=False)
    assert len(unidentified) == 4  # Keysight USB x2 + 2 LAN; Tek and serial filtered out
