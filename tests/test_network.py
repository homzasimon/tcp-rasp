import csv
import socket
import tempfile
import threading
import time
import unittest
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from tcp_pulse.protocol import FRAME, PING, PONG, read_frame
from tcp_pulse.server import local_server
from tcp_pulse.session import Sample, Settings, export_csv, measure, summarize


@contextmanager
def scripted_peer(*connections):
    """Run each connection script once, in order, and surface thread failures."""
    failures = []
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        listener.settimeout(4)

        def serve():
            try:
                for script in connections:
                    sock, _ = listener.accept()
                    with sock:
                        sock.settimeout(3)
                        script(sock)
            except Exception as exc:
                failures.append(exc)

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        try:
            yield listener.getsockname()[1]
        finally:
            thread.join(5)
        if thread.is_alive():
            raise AssertionError("Scripted peer did not finish.")
        if failures:
            raise failures[0]


def take(sock):
    return read_frame(sock, time.monotonic() + 2)


def reply(sock):
    _, sequence = take(sock)
    sock.sendall(FRAME.pack(PONG, sequence))


def run(port, count=1, **options):
    settings = Settings(port=port, count=count, interval_ms=100, **options)
    return list(measure(settings, threading.Event()))


class NetworkTests(unittest.TestCase):
    def test_server_handles_fragmented_and_coalesced_requests(self):
        with local_server() as port, socket.create_connection(("127.0.0.1", port)) as sock:
            first = FRAME.pack(PING, 1)
            sock.sendall(first[:3])
            sock.sendall(first[3:] + FRAME.pack(PING, 2))
            self.assertEqual(take(sock), (PONG, 1))
            self.assertEqual(take(sock), (PONG, 2))

    def test_server_closes_unrecognized_protocol(self):
        with local_server() as port, socket.create_connection(("127.0.0.1", port)) as sock:
            sock.sendall(FRAME.pack(b"NOPE", 1))
            sock.settimeout(2)
            self.assertEqual(sock.recv(1), b"")

    def test_server_accepts_two_live_clients(self):
        with local_server() as port:
            with socket.create_connection(("127.0.0.1", port)) as first:
                with socket.create_connection(("127.0.0.1", port)) as second:
                    for sequence, sock in enumerate((first, second, first), start=1):
                        sock.sendall(FRAME.pack(PING, sequence))
                        self.assertEqual(take(sock), (PONG, sequence))

    def test_client_reuses_connection_and_reads_partial_replies(self):
        def handle(sock):
            for number in (1, 2, 3):
                self.assertEqual(take(sock), (PING, number))
                frame = FRAME.pack(PONG, number)
                sock.sendall(frame[:2])
                time.sleep(0.01)
                sock.sendall(frame[2:])

        with scripted_peer(handle) as port:
            samples = run(port, 3)
        self.assertEqual([s.number for s in samples], [1, 2, 3])
        self.assertTrue(all(s.status == "ok" and s.rtt_ms > 0 for s in samples))

    def test_wrong_sequence_reconnects(self):
        def wrong_sequence(sock):
            _, seq = take(sock)
            sock.sendall(FRAME.pack(PONG, seq + 1))

        with scripted_peer(wrong_sequence, reply) as port:
            samples = run(port, 2)
        self.assertEqual([s.status for s in samples], ["protocol_error", "ok"])

    def test_partial_reply_and_disconnect(self):
        def drop(sock):
            take(sock)
            sock.sendall(b"TP")

        with scripted_peer(drop) as port:
            sample, = run(port)
        self.assertEqual(sample.status, "disconnected")
        self.assertIsNone(sample.rtt_ms)

    def test_timed_out_stream_is_closed_before_retry(self):
        def stalled(sock):
            take(sock)
            self.assertEqual(sock.recv(1), b"")

        with scripted_peer(stalled, reply) as port:
            samples = run(port, 2, timeout_ms=150)
        self.assertEqual([s.status for s in samples], ["timeout", "ok"])

    def test_connection_refused_is_recorded(self):
        with socket.socket() as reserved:
            reserved.bind(("127.0.0.1", 0))
            sample, = run(reserved.getsockname()[1], timeout_ms=5000)
        self.assertEqual(sample.status, "connect_error")

    def test_stop_interrupts_interval(self):
        stop = threading.Event()
        with local_server() as port:
            stream = measure(Settings(port=port, count=2, interval_ms=10000), stop)
            self.assertEqual(next(stream).status, "ok")
            stop.set()
            started = time.monotonic()
            self.assertEqual(list(stream), [])
            self.assertLess(time.monotonic() - started, 1)


class ReportTests(unittest.TestCase):
    def test_summary_excludes_failures_and_uses_nearest_rank_p95(self):
        at = datetime.now(timezone.utc)
        samples = [Sample(i, at, "ok", float(i)) for i in range(1, 21)]
        samples.append(Sample(21, at, "timeout"))
        result = summarize(samples)
        self.assertEqual((result.attempts, result.replies), (21, 20))
        self.assertEqual((result.median_ms, result.p95_ms, result.max_ms), (10.5, 19, 20))

    def test_empty_and_failed_sessions_have_no_latency(self):
        self.assertIsNone(summarize([]).median_ms)
        result = summarize([Sample(1, datetime.now(timezone.utc), "timeout")])
        self.assertEqual(result.replies, 0)
        self.assertIsNone(result.p95_ms)

    def test_csv_quotes_details_and_leaves_failed_timing_empty(self):
        at = datetime.now(timezone.utc)
        samples = [Sample(1, at, "ok", 1.25), Sample(2, at, "timeout", detail="late, again")]
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "report.csv"
            export_csv(path, Settings(host="pi.local"), samples)
            with path.open(newline="", encoding="utf-8") as stream:
                rows = list(csv.DictReader(stream))
        self.assertEqual(rows[0]["host"], "pi.local")
        self.assertEqual(float(rows[0]["rtt_ms"]), 1.25)
        self.assertTrue(rows[0]["time_utc"].endswith("+00:00"))
        self.assertEqual((rows[1]["rtt_ms"], rows[1]["detail"]), ("", "late, again"))

    def test_settings_validate_ranges_and_format_ipv6(self):
        for invalid in (
            {"host": " "}, {"port": 0}, {"count": 1001},
            {"interval_ms": 99}, {"timeout_ms": 10001},
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                Settings(**invalid)
        self.assertEqual(Settings(host="::1").endpoint, "[::1]:8765")
