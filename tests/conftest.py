"""Fixtures. Hardware tests need --resource (or INFINIIUM_RESOURCE)."""

from __future__ import annotations

import os
from collections.abc import Iterator

import pytest

from infiniium import Infiniium, InfiniiumError
from infiniium.sim import SimServer, SimulatedInfiniium
from infiniium.testing import RecordingTransport, simulated_scope
from infiniium.transport import SimTransport


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--resource",
        default=os.environ.get("INFINIIUM_RESOURCE"),
        help="Resource of a real scope; enables tests marked 'hardware'.",
    )
    parser.addoption("--backend", default=None, help="VISA backend for hardware tests (e.g. @py).")


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if config.getoption("--resource"):
        return
    skip = pytest.mark.skip(reason="no --resource / INFINIIUM_RESOURCE given")
    for item in items:
        if "hardware" in item.keywords:
            item.add_marker(skip)


@pytest.fixture
def sim() -> SimulatedInfiniium:
    return SimulatedInfiniium()


@pytest.fixture
def scope_rec() -> tuple[Infiniium, RecordingTransport]:
    """A scope on the in-process simulator plus a recorder of everything sent."""
    return simulated_scope()


@pytest.fixture
def scope(scope_rec: tuple[Infiniium, RecordingTransport]) -> Infiniium:
    return scope_rec[0]


@pytest.fixture
def rec(scope_rec: tuple[Infiniium, RecordingTransport]) -> RecordingTransport:
    return scope_rec[1]


def make_scope(instrument: SimulatedInfiniium, **kw: object) -> tuple[Infiniium, RecordingTransport]:
    r = RecordingTransport(SimTransport(instrument))
    s = Infiniium(r, **kw)  # type: ignore[arg-type]
    r.reset()
    return s, r


@pytest.fixture
def sim_server() -> Iterator[SimServer]:
    srv = SimServer(port=0).start()
    try:
        yield srv
    finally:
        srv.stop()


@pytest.fixture
def socket_scope(sim_server: SimServer) -> Iterator[Infiniium]:
    s = Infiniium.connect(f"127.0.0.1:{sim_server.port}", timeout=5)
    try:
        yield s
    finally:
        s.close()


@pytest.fixture(scope="session")
def hw_scope(request: pytest.FixtureRequest) -> Iterator[Infiniium]:
    resource = request.config.getoption("--resource")
    if not resource:
        pytest.skip("no hardware")
    try:
        s = Infiniium.connect(resource, backend=request.config.getoption("--backend"))
    except InfiniiumError as exc:
        pytest.exit(f"Cannot connect to {resource}: {exc}", returncode=2)
    try:
        yield s
    finally:
        s.close()
