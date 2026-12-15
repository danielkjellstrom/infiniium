"""TCP server exposing the simulator like the scope's port 5025."""

from __future__ import annotations

import socketserver
import threading

from ..ieee488 import split_program_messages
from .simulator import SimulatedInfiniium


class _Handler(socketserver.BaseRequestHandler):
    server: SimServer

    def handle(self) -> None:
        buf = b""
        while True:
            try:
                data = self.request.recv(1 << 20)
            except OSError:
                return
            if not data:
                return
            buf += data
            messages, buf = split_program_messages(buf)
            for msg in messages:
                with self.server.lock:
                    responses = self.server.instrument.process(msg)
                if responses:
                    try:
                        self.request.sendall(b";".join(responses) + b"\n")
                    except OSError:
                        return


class SimServer(socketserver.ThreadingTCPServer):
    """Threaded TCP server around one shared :class:`SimulatedInfiniium`.

    Use ``port=0`` to get a free port (read it back from :attr:`port`)::

        with SimServer(port=0) as srv:
            srv.start()
            scope = Infiniium.connect(f"127.0.0.1:{srv.port}")
    """

    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, host: str = "127.0.0.1", port: int = 5025, instrument: SimulatedInfiniium | None = None) -> None:
        super().__init__((host, port), _Handler)
        self.instrument = instrument or SimulatedInfiniium()
        self.lock = threading.Lock()
        self._thread: threading.Thread | None = None

    @property
    def port(self) -> int:
        return int(self.server_address[1])

    def start(self) -> SimServer:
        self._thread = threading.Thread(target=self.serve_forever, name="infiniium-sim", daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        if self._thread is not None:
            self.shutdown()
            self._thread.join(timeout=5)
            self._thread = None
        self.server_close()

    def __exit__(self, *exc: object) -> None:
        self.stop()
