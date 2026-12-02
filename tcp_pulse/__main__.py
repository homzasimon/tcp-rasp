"""Command-line entry points for the desktop, server and measurement client."""

import argparse
import sys
import threading
from contextlib import nullcontext
from dataclasses import replace
from pathlib import Path

from .protocol import DEFAULT_PORT
from .server import local_server, open_server
from .session import STATUS_LABEL, Settings, duration, export_csv, measure, summarize


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m tcp_pulse", description="Measure TCP application round-trip time."
    )
    commands = parser.add_subparsers(dest="command")
    commands.add_parser("gui", help="open the desktop app (default)")
    server = commands.add_parser("serve", help="start a companion server")
    server.add_argument(
        "--bind", default="127.0.0.1", metavar="ADDRESS",
        help="local address to listen on (default 127.0.0.1)",
    )
    server.add_argument("--port", type=int, default=DEFAULT_PORT)
    run = commands.add_parser("run", help="measure a companion server")
    run.add_argument("host", help="server IP address or hostname")
    run.add_argument("--port", type=int, default=DEFAULT_PORT)
    demo = commands.add_parser("demo", help="measure a temporary local server")
    for sub in (run, demo):
        sub.add_argument("--count", type=int, default=30, help="number of attempts (default 30)")
        sub.add_argument(
            "--interval", type=int, default=500, metavar="MS",
            help="pause after each attempt (default 500 ms)",
        )
        sub.add_argument(
            "--timeout", type=int, default=1500, metavar="MS",
            help="connection or reply deadline (default 1500 ms)",
        )
        sub.add_argument("--csv", type=Path, metavar="PATH", help="save a CSV report")
    return parser


def run_client(settings: Settings, demo: bool, path: Path | None) -> int:
    samples = []
    interrupted = False
    with local_server() if demo else nullcontext(settings.port) as port:
        settings = replace(settings, port=port)
        print(f"Measuring {settings.endpoint} ({settings.count} attempts)", flush=True)
        try:
            for sample in measure(settings, threading.Event()):
                samples.append(sample)
                result = duration(sample.rtt_ms) if sample.status == "ok" else STATUS_LABEL[sample.status]
                note = f" ({sample.detail})" if sample.detail else ""
                print(f"{sample.number:4}  {result}{note}", flush=True)
        except KeyboardInterrupt:
            interrupted = True
    summary = summarize(samples)
    print(
        f"Replies {summary.replies}/{summary.attempts}  |  Median {duration(summary.median_ms)}"
        f"  |  P95 {duration(summary.p95_ms)}  |  Max {duration(summary.max_ms)}"
    )
    if path:
        export_csv(path, settings, samples)
        print(f"Saved {path}")
    if interrupted:
        return 130
    return 0 if summary.replies == settings.count else 1


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command in (None, "gui"):
            try:
                from .gui import launch
            except ImportError as exc:
                raise RuntimeError(
                    "The desktop app requires Tkinter. "
                    "The run, demo and serve commands work without it."
                ) from exc
            launch()
            return 0
        if args.command == "serve":
            if not 0 <= args.port <= 65535:
                parser.error("port must be between 0 and 65535")
            with open_server(args.bind, args.port) as server:
                host, port = server.server_address[:2]
                endpoint = Settings(host, port).endpoint
                print(f"Listening on {endpoint} (Ctrl+C to stop)", flush=True)
                server.serve_forever()
            return 0
        settings = Settings(
            getattr(args, "host", "127.0.0.1"), getattr(args, "port", DEFAULT_PORT),
            args.count, args.interval, args.timeout,
        )
        return run_client(settings, args.command == "demo", args.csv)
    except ValueError as exc:
        parser.error(str(exc))
    except (OSError, RuntimeError) as exc:
        print(f"TCP Pulse: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
