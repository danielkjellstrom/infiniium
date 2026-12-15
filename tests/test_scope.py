from __future__ import annotations

import logging

import pytest

from infiniium import Infiniium, InstrumentError, TimeoutError, UnknownCommandError, ValidationError
from infiniium.scope import Identity, ModelInfo
from infiniium.sim import SimulatedInfiniium
from infiniium.testing import RecordingTransport
from infiniium.transport import SimTransport

from .conftest import make_scope


def test_initialize_sequence() -> None:
    rec = RecordingTransport(SimTransport())
    Infiniium(rec)
    assert rec.sent[:3] == ["*CLS", ":SYSTem:HEADer OFF", ":SYSTem:LONGform OFF"]
    assert "*IDN?" in rec.sent


def test_identity(scope: Infiniium) -> None:
    assert scope.idn == Identity("KEYSIGHT TECHNOLOGIES", "MSOS804A", "SIM0000001", "06.72.00000")
    assert scope.info.bandwidth_hz == 8e9
    assert scope.info.digital_channels == 16
    assert "MSOS804A" in repr(scope)
    assert scope.options == ["SIM"]


@pytest.mark.parametrize(
    ("model", "digital", "bw", "s_series"),
    [
        ("MSOS804A", 16, 8e9, True),
        ("DSOS254A", 0, 2.5e9, True),
        ("MSOS054A", 16, 500e6, True),
        ("DSO9404A", 0, None, False),
        ("MSOX4154A", 16, None, False),
    ],
)
def test_model_info(model: str, digital: int, bw: float | None, s_series: bool) -> None:
    info = ModelInfo.from_model(model)
    assert (info.digital_channels, info.bandwidth_hz, info.is_s_series) == (digital, bw, s_series)


def test_dso_model_has_no_digital(caplog: pytest.LogCaptureFixture) -> None:
    s, _ = make_scope(SimulatedInfiniium(idn="KEYSIGHT TECHNOLOGIES,DSOS804A,X,1"))
    with pytest.raises(ValidationError, match="no digital"):
        s.digital(0)
    with pytest.raises(ValidationError):
        s.enable_digital()


def test_warns_for_other_vendors(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING, logger="infiniium"):
        make_scope(SimulatedInfiniium(idn="ACME,SCOPE1,1,1"))
    assert any("does not identify" in r.message for r in caplog.records)
    assert any("not an Infiniium S-Series" in r.message for r in caplog.records)


class TestErrors:
    def test_instrument_error_raised(self, scope: Infiniium) -> None:
        with pytest.raises(InstrumentError) as ei:
            scope.write(":ACQuire:SRATe:ANALog 1E12")
        assert ei.value.errors == [(-222, "Data out of range")]
        assert ei.value.command == ":ACQuire:SRATe:ANALog 1E12"
        assert scope.read_errors() == []  # queue was drained

    def test_unknown_header_caught_locally(self, scope: Infiniium, rec: RecordingTransport) -> None:
        with pytest.raises(UnknownCommandError):
            scope.write(":TIMEBASE:SCALEE 1")
        assert rec.sent == []

    def test_unknown_header_reported_by_scope_when_unvalidated(self, scope: Infiniium) -> None:
        with pytest.raises(InstrumentError, match="-113"):
            scope.write(":TIMEBASE:SCALEE 1", validate=False)

    def test_check_errors_off(self, sim: SimulatedInfiniium) -> None:
        s, rec = make_scope(sim, check_errors=False)
        s.write(":TIMEBASE:SCALEE 1", validate=False)
        assert not any(c.startswith(":SYSTem:ERRor") for c in rec.sent)
        assert s.read_errors() == [(-113, "Undefined header")]

    def test_validate_off_globally(self, sim: SimulatedInfiniium) -> None:
        s, _ = make_scope(sim, validate=False)
        with pytest.raises(InstrumentError):
            s.write(":NOT:REAL 1")

    def test_query_timeout_reports_instrument_error(self, sim: SimulatedInfiniium) -> None:
        s, _ = make_scope(sim)
        # no answer to an undefined query -> timeout, like the real scope
        with pytest.raises(InstrumentError, match="Undefined header"):
            s.query(":NOT:REAL?", validate=False)

    def test_query_timeout_without_queue_entry(self, sim: SimulatedInfiniium) -> None:
        s, _ = make_scope(sim)
        with pytest.raises(TimeoutError):
            s.transport.read()

    def test_error_queue_overflow(self, sim: SimulatedInfiniium) -> None:
        s, _ = make_scope(sim, check_errors=False)
        for _ in range(40):
            s.write(":BAD", validate=False)
        errs = s.read_errors()
        assert len(errs) == 30
        assert errs[-1] == (-350, "Queue overflow")

    def test_history(self, scope: Infiniium) -> None:
        scope.run()
        assert list(scope.history)[-1] == ":RUN"


class TestAcquisition:
    def test_single_and_wait(self, scope: Infiniium, rec: RecordingTransport) -> None:
        scope.single()
        assert rec.writes[-2:] == [":STOP", ":SINGle"]
        scope.wait_for_acquisition(timeout=1)
        assert scope.run_state == "STOP"

    def test_stale_done_flag_is_cleared(self, sim: SimulatedInfiniium) -> None:
        s, _ = make_scope(sim)
        s.digitize()  # leaves PDER set
        sim.trigger_ready = False
        s.trigger.sweep = "TRIGgered"
        s.single()
        with pytest.raises(TimeoutError, match="no trigger"):
            s.wait_for_acquisition(timeout=0.1)

    def test_force_trigger_after(self, sim: SimulatedInfiniium) -> None:
        s, rec = make_scope(sim)
        sim.trigger_ready = False
        s.trigger.sweep = "TRIGgered"
        wf = s.capture(1, timeout=1, force_trigger_after=0.05)
        assert "*TRG" in rec.writes
        assert len(wf) > 0

    def test_capture_many(self, scope: Infiniium) -> None:
        wfs = scope.capture([1, "CHAN2", "channel3"])
        assert set(wfs) == {"CHAN1", "CHAN2", "CHAN3"}  # type: ignore[arg-type]

    def test_digitize(self, scope: Infiniium, rec: RecordingTransport) -> None:
        scope.digitize(1, 2)
        assert rec.writes == [":VIEW CHAN1", ":VIEW CHAN2", ":STOP", ":SINGle"]

    def test_digitize_without_trigger_stops_scope(self, sim: SimulatedInfiniium) -> None:
        s, rec = make_scope(sim)
        sim.trigger_ready = False
        s.trigger.sweep = "TRIGgered"
        with pytest.raises(TimeoutError):
            s.digitize(timeout=0.1)
        assert rec.writes[-1] == ":STOP"
        assert s.run_state == "STOP"

    def test_unresponsive_scope_hint(self, sim: SimulatedInfiniium, monkeypatch: pytest.MonkeyPatch) -> None:
        t = SimTransport(sim)
        monkeypatch.setattr(t, "read", lambda: (_ for _ in ()).throw(TimeoutError("Timeout reading")))
        with pytest.raises(TimeoutError, match="Force Trigger"):
            Infiniium(t)

    def test_reset_reinitialises(self, scope: Infiniium, rec: RecordingTransport) -> None:
        scope.ch1.scale = 2
        rec.reset()
        scope.reset()
        assert rec.writes[:4] == ["*RST", "*CLS", ":SYSTem:HEADer OFF", ":SYSTem:LONGform OFF"]
        assert scope.ch1.scale == pytest.approx(0.1)

    def test_default_setup(self, scope: Infiniium) -> None:
        scope.ch1.scale = 2
        scope.default_setup()
        assert scope.ch1.scale == pytest.approx(0.1)

    def test_autoscale(self, scope: Infiniium) -> None:
        scope.autoscale()
        assert scope.ch1.offset == 2.5


class TestSetupPreservation:
    def test_restored(self, scope: Infiniium) -> None:
        scope.ch1.scale = 1.0
        with scope.preserved_setup():
            scope.ch1.scale = 0.2
            assert scope.ch1.scale == 0.2
        assert scope.ch1.scale == 1.0

    def test_restored_on_exception(self, scope: Infiniium) -> None:
        scope.timebase.scale = 1e-3
        with pytest.raises(RuntimeError), scope.preserved_setup():
            scope.timebase.scale = 1e-9
            raise RuntimeError("test failed half way")
        assert scope.timebase.scale == 1e-3

    def test_setup_blob(self, scope: Infiniium) -> None:
        blob = scope.system.get_setup()
        assert isinstance(blob, bytes) and len(blob) > 10


def test_temporary_timeout(scope: Infiniium) -> None:
    scope.timeout = 3
    with scope.temporary_timeout(42):
        assert scope.timeout == 42
    assert scope.timeout == 3


def test_context_manager_closes() -> None:
    with Infiniium.connect("SIM") as s:
        assert s.idn.model == "MSOS804A"
