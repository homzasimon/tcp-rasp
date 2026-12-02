import csv
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch


def cli(*args):
    return subprocess.run(
        [sys.executable, "-m", "tcp_pulse", *args],
        capture_output=True, text=True, timeout=10,
    )


class CommandTests(unittest.TestCase):
    def test_standalone_demo_without_display(self):
        with patch.dict(os.environ, {"DISPLAY": ""}):
            result = cli("demo", "--count", "2", "--interval", "100")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Replies 2/2", result.stdout)

    def test_server_and_client_processes_with_csv(self):
        with subprocess.Popen(
            [sys.executable, "-m", "tcp_pulse", "serve", "--port", "0"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        ) as server:
            try:
                line = server.stdout.readline()
                match = re.search(r"Listening on 127\.0\.0\.1:(\d+)", line)
                self.assertIsNotNone(match, line)
                with tempfile.TemporaryDirectory() as work:
                    path = Path(work) / "report.csv"
                    result = cli("run", "127.0.0.1", "--port", match[1], "--count", "1", "--csv", str(path))
                    self.assertEqual(result.returncode, 0, result.stderr)
                    with path.open(newline="", encoding="utf-8") as stream:
                        row, = csv.DictReader(stream)
                    self.assertEqual(row["status"], "ok")
                    self.assertEqual(row["port"], match[1])
            finally:
                server.terminate()
                server.wait(timeout=5)

    def test_invalid_settings_exit_two(self):
        result = cli("demo", "--count", "0")
        self.assertEqual(result.returncode, 2)
        self.assertIn("Samples", result.stderr)

    def test_unavailable_server_exit_one(self):
        with socket.socket() as reserved:
            reserved.bind(("127.0.0.1", 0))
            port = str(reserved.getsockname()[1])
            result = cli("run", "127.0.0.1", "--port", port, "--count", "1", "--timeout", "5000")
        self.assertEqual(result.returncode, 1)
        self.assertIn("Connection failed", result.stdout)


class DesktopTests(unittest.TestCase):
    def setUp(self):
        try:
            import tkinter as tk
        except ImportError:
            self.skipTest("Tk is unavailable")
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        from tcp_pulse.gui import PulseWindow

        self.window = PulseWindow(self.root)
        self.root.withdraw()
        self.addCleanup(self.window.close)

    def pump_until(self, predicate):
        limit = time.monotonic() + 6
        while not predicate() and time.monotonic() < limit:
            self.root.update()
            time.sleep(0.01)
        self.assertTrue(predicate())

    def test_local_demo_updates_table_statistics_and_exports(self):
        window = self.window
        window.host.set("keep-this-host.local")
        window.count.set("3")
        window.interval.set("100")
        window.demo_button.invoke()
        self.pump_until(lambda: not window.running)
        self.assertEqual(window.state.get(), "Complete")
        self.assertEqual(window.host.get(), "keep-this-host.local")
        self.assertEqual(window.metrics[0].get(), "3 / 3")
        self.assertEqual(len(window.table.get_children()), 3)
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "desktop.csv"
            with patch("tcp_pulse.gui.filedialog.asksaveasfilename", return_value=str(path)):
                window.export_button.invoke()
            with path.open(newline="", encoding="utf-8") as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual([row["host"] for row in rows], ["127.0.0.1"] * 3)

    def test_can_stop_then_start_again(self):
        window = self.window
        window.count.set("20")
        window.interval.set("1000")
        window.demo_button.invoke()
        self.pump_until(lambda: len(window.samples) == 1)
        window.stop_button.invoke()
        self.pump_until(lambda: not window.running)
        self.assertEqual(window.state.get(), "Stopped")
        self.assertEqual(len(window.samples), 1)
        window.count.set("1")
        window.demo_button.invoke()
        self.pump_until(lambda: not window.running)
        self.assertEqual(window.metrics[0].get(), "1 / 1")
        self.assertEqual(window.state.get(), "Complete")

    def test_invalid_input_leaves_window_ready(self):
        self.window.port.set("abc")
        self.window.run_button.invoke()
        self.assertFalse(self.window.running)
        self.assertIn("whole numbers", self.window.status.get())
