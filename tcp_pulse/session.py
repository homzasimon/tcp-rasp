"""Run one sequential probe stream and turn its replies into a report."""

import csv
import math
import os
import socket
import statistics
import tempfile
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator, Sequence

from .protocol import DEFAULT_PORT, FRAME, PING, PONG, ProtocolError, read_frame

STATUS_LABEL = {
    "ok": "Reply",
    "connect_error": "Connection failed",
    "connect_timeout": "Connection timed out",
    "timeout": "Reply timed out",
    "disconnected": "Disconnected",
    "protocol_error": "Unexpected reply",
}


@dataclass(frozen=True)
class Settings:
    host: str = "127.0.0.1"
    port: int = DEFAULT_PORT
    count: int = 30
    interval_ms: int = 500
    timeout_ms: int = 1500

    def __post_init__(self) -> None:
        if not self.host or "\x00" in self.host or any(ch.isspace() for ch in self.host):
            raise ValueError("Enter a hostname or IP address without spaces.")
        for label, value, low, high in (
            ("Port", self.port, 1, 65535),
            ("Samples", self.count, 1, 1000),
            ("Interval in ms", self.interval_ms, 100, 10000),
            ("Timeout in ms", self.timeout_ms, 100, 10000),
        ):
            if not low <= value <= high:
                raise ValueError(f"{label} must be between {low} and {high}.")

    @property
    def endpoint(self) -> str:
        host = f"[{self.host}]" if ":" in self.host else self.host
        return f"{host}:{self.port}"


@dataclass(frozen=True)
class Sample:
    number: int
    at: datetime
    status: str
    rtt_ms: float | None = None
    detail: str = ""


@dataclass(frozen=True)
class Summary:
    attempts: int
    replies: int
    median_ms: float | None
    p95_ms: float | None
    max_ms: float | None


def summarize(samples: Sequence[Sample]) -> Summary:
    times = sorted(s.rtt_ms for s in samples if s.rtt_ms is not None)
    if not times:
        return Summary(len(samples), 0, None, None, None)
    return Summary(
        len(samples), len(times), statistics.median(times),
        times[math.ceil(0.95 * len(times)) - 1], times[-1],
    )


def duration(value: float | None) -> str:
    return "—" if value is None else f"{value:.3f} ms"


def probe(sock: socket.socket, number: int, timeout: float) -> float:
    request = FRAME.pack(PING, number)
    sock.settimeout(timeout)
    deadline = time.monotonic() + timeout
    start = time.perf_counter_ns()
    sock.sendall(request)
    tag, sequence = read_frame(sock, deadline)
    elapsed = (time.perf_counter_ns() - start) / 1_000_000
    if (tag, sequence) != (PONG, number):
        raise ProtocolError("Reply tag or sequence did not match the request.")
    return elapsed


def measure(settings: Settings, stop: threading.Event) -> Iterator[Sample]:
    sock = None
    timeout = settings.timeout_ms / 1000
    try:
        for number in range(1, settings.count + 1):
            if stop.is_set():
                break
            at = datetime.now(timezone.utc)
            try:
                if sock is None:
                    sock = socket.create_connection((settings.host, settings.port), timeout)
                    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                elapsed = probe(sock, number, timeout)
                sample = Sample(number, at, "ok", elapsed)
            except TimeoutError as exc:
                status = "connect_timeout" if sock is None else "timeout"
                sample = Sample(number, at, status, detail=str(exc))
            except ProtocolError as exc:
                sample = Sample(number, at, "protocol_error", detail=str(exc))
            except (OSError, EOFError, UnicodeError) as exc:
                status = "connect_error" if sock is None else "disconnected"
                sample = Sample(number, at, status, detail=str(exc))
            if sample.status != "ok" and sock is not None:
                sock.close()
                sock = None
            yield sample
            if number < settings.count and stop.wait(settings.interval_ms / 1000):
                break
    finally:
        if sock is not None:
            sock.close()


def export_csv(path: Path, settings: Settings, samples: Sequence[Sample]) -> None:
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="", dir=path.parent, delete=False
        ) as stream:
            temporary = Path(stream.name)
            writer = csv.writer(stream)
            writer.writerow(("host", "port", "sequence", "time_utc", "status", "rtt_ms", "detail"))
            for sample in samples:
                writer.writerow((
                    settings.host, settings.port, sample.number,
                    sample.at.isoformat(timespec="milliseconds"), sample.status,
                    "" if sample.rtt_ms is None else f"{sample.rtt_ms:.6f}", sample.detail,
                ))
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
