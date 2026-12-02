"""Native desktop view. Socket work stays off the Tk event loop."""

import queue
import threading
import tkinter as tk
from contextlib import nullcontext
from dataclasses import replace
from pathlib import Path
from tkinter import filedialog, font, ttk

from .chart import GRID, INK, MUTED, PAPER, TEAL, LatencyChart
from .protocol import DEFAULT_PORT
from .server import local_server
from .session import STATUS_LABEL, Sample, Settings, duration, export_csv, measure, summarize


def configure_style(root: tk.Tk) -> None:
    style = ttk.Style(root)
    style.theme_use("clam")
    family = font.nametofont("TkDefaultFont", root=root).actual("family")
    style.configure(".", font="TkDefaultFont")
    style.configure("TFrame", background=PAPER)
    style.configure("TLabel", background=PAPER, foreground=INK)
    style.configure("Title.TLabel", font=(family, 20, "bold"))
    style.configure("State.TLabel", foreground=MUTED)
    style.configure("TButton", padding=(12, 6))
    style.configure("Accent.TButton", foreground="white", background=TEAL)
    style.map(
        "Accent.TButton",
        background=[("disabled", "#dce4df"), ("active", "#0c5046")],
        foreground=[("disabled", "#536b65")],
    )
    style.configure("Panel.TFrame", background="white")
    style.configure("Panel.TLabel", background="white", foreground=MUTED)
    style.configure("Value.TLabel", background="white", foreground=INK, font=(family, 15, "bold"))
    style.configure("Section.TLabel", font=(family, 11, "bold"))
    style.configure("PlotTitle.TLabel", background="white", font=(family, 11, "bold"))
    style.configure(
        "Treeview", rowheight=30, fieldbackground="white", background="white", foreground=INK
    )
    style.map("Treeview", background=[("selected", TEAL)], foreground=[("selected", "white")])
    root.configure(background=PAPER)


class PulseWindow:
    def __init__(self, root: tk.Tk):
        self.root = root
        root.title("TCP Pulse")
        root.geometry("840x720")
        root.minsize(630, 620)
        configure_style(root)
        self.events = queue.Queue()
        self.stop_event = threading.Event()
        self.running = False
        self.settings: Settings | None = None
        self.samples: list[Sample] = []
        self.host = tk.StringVar(value="127.0.0.1")
        self.port = tk.StringVar(value=str(DEFAULT_PORT))
        self.count = tk.StringVar(value="30")
        self.interval = tk.StringVar(value="500")
        self.state = tk.StringVar(value="Ready")
        self.status = tk.StringVar(value="Local demo starts a companion server on this computer.")
        self.metrics = [tk.StringVar(value=value) for value in ("0 / 0", "—", "—", "—")]

        page = ttk.Frame(root, padding=(24, 18, 24, 12))
        page.pack(fill="both", expand=True)
        page.columnconfigure(0, weight=1)
        page.rowconfigure(4, weight=2)
        page.rowconfigure(6, weight=1)
        header = ttk.Frame(page)
        header.grid(row=0, column=0, sticky="ew", pady=(0, 14))
        ttk.Label(header, text="TCP Pulse", style="Title.TLabel").pack(side="left")
        ttk.Label(header, textvariable=self.state, style="State.TLabel").pack(side="right")

        form = ttk.Frame(page)
        form.grid(row=1, column=0, sticky="ew")
        form.columnconfigure(0, weight=1)
        self.inputs = []
        for col, (label, variable, width) in enumerate((
            ("Server address", self.host, 19), ("Port", self.port, 7),
            ("Samples", self.count, 8), ("Interval (ms)", self.interval, 11),
        )):
            pad = (0, 10 if col < 3 else 0)
            ttk.Label(form, text=label).grid(row=0, column=col, sticky="w", padx=pad)
            entry = ttk.Entry(form, textvariable=variable, width=width)
            entry.grid(row=1, column=col, sticky="ew", padx=pad, pady=(4, 0))
            entry.bind("<Return>", lambda _: self.start(False))
            self.inputs.append(entry)

        actions = ttk.Frame(page)
        actions.grid(row=2, column=0, sticky="w", pady=(10, 14))
        self.run_button = ttk.Button(
            actions, text="Run test", style="Accent.TButton", command=lambda: self.start(False)
        )
        self.demo_button = ttk.Button(actions, text="Local demo", command=lambda: self.start(True))
        self.stop_button = ttk.Button(actions, text="Stop", command=self.stop)
        for button in (self.run_button, self.demo_button, self.stop_button):
            button.pack(side="left", padx=(0, 6))

        metrics = self.panel(page, 3)
        names = ("Replies / attempts", "Median", "95th percentile", "Maximum")
        for col, (label, value) in enumerate(zip(names, self.metrics)):
            metrics.columnconfigure(col, weight=1, uniform="metric")
            ttk.Label(metrics, text=label, style="Panel.TLabel").grid(
                row=0, column=col, sticky="w", padx=10, pady=(8, 0)
            )
            ttk.Label(metrics, textvariable=value, style="Value.TLabel").grid(
                row=1, column=col, sticky="w", padx=10, pady=(2, 8)
            )

        plot = self.panel(page, 4)
        plot.columnconfigure(0, weight=1)
        plot.rowconfigure(1, weight=1)
        caption = ttk.Frame(plot, style="Panel.TFrame")
        caption.grid(row=0, column=0, sticky="ew", padx=12, pady=(8, 0))
        ttk.Label(caption, text="Round-trip time (ms)", style="PlotTitle.TLabel").pack(side="left")
        ttk.Label(caption, text="Last 60 samples", style="Panel.TLabel").pack(side="right")
        self.chart = LatencyChart(plot)
        self.chart.grid(row=1, column=0, sticky="nsew", padx=4, pady=(2, 0))

        results = ttk.Frame(page)
        results.grid(row=5, column=0, sticky="ew", pady=(8, 4))
        ttk.Label(results, text="Samples", style="Section.TLabel").pack(side="left")
        self.export_button = ttk.Button(results, text="Export CSV…", command=self.save)
        self.export_button.pack(side="right")
        table_frame = ttk.Frame(page)
        table_frame.grid(row=6, column=0, sticky="nsew")
        columns = ("number", "time", "rtt", "result")
        self.table = ttk.Treeview(
            table_frame, show="headings", columns=columns, height=3, selectmode="browse"
        )
        titles = ("#", "Local time", "Round trip", "Result")
        for key, title, width in zip(columns, titles, (42, 105, 110, 250)):
            self.table.heading(key, text=title, anchor="w")
            self.table.column(key, width=width, minwidth=40, anchor="w", stretch=key == "result")
        scroll = ttk.Scrollbar(table_frame, orient="vertical", command=self.table.yview)
        self.table.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.table.pack(fill="both", expand=True)
        ttk.Label(page, textvariable=self.status, style="State.TLabel", wraplength=565).grid(
            row=7, column=0, sticky="ew", pady=(8, 0)
        )
        self.set_controls()
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.timer = root.after(45, self.poll)

    @staticmethod
    def panel(page, row: int) -> tk.Frame:
        panel = tk.Frame(page, background="white", highlightbackground=GRID, highlightthickness=1)
        panel.grid(row=row, column=0, sticky="nsew", pady=(0, 8) if row == 3 else 0)
        return panel

    def set_controls(self) -> None:
        for widget in (*self.inputs, self.run_button, self.demo_button):
            widget.state(["disabled"] if self.running else ["!disabled"])
        self.stop_button.state(["!disabled"] if self.running else ["disabled"])
        self.export_button.state(["!disabled"] if self.samples and not self.running else ["disabled"])

    def start(self, demo: bool) -> None:
        if self.running:
            return
        try:
            port = DEFAULT_PORT if demo else int(self.port.get())
            count, interval = int(self.count.get()), int(self.interval.get())
        except ValueError:
            self.status.set("Port, samples and interval must be whole numbers.")
            return
        try:
            settings = Settings(
                "127.0.0.1" if demo else self.host.get().strip(), port, count, interval
            )
        except ValueError as exc:
            self.status.set(str(exc))
            return
        self.running = True
        self.settings = settings
        self.stop_event = threading.Event()
        self.samples.clear()
        self.table.delete(*self.table.get_children())
        self.refresh()
        self.state.set("Running")
        self.status.set("Starting local server…" if demo else f"Connecting to {settings.endpoint}…")
        self.set_controls()
        threading.Thread(target=self.worker, args=(settings, demo, self.stop_event), daemon=True).start()

    def worker(self, settings: Settings, demo: bool, cancel: threading.Event) -> None:
        error = ""
        try:
            with local_server() if demo else nullcontext(settings.port) as port:
                settings = replace(settings, port=port)
                self.events.put(("start", settings))
                for sample in measure(settings, cancel):
                    self.events.put(("sample", sample))
        except (OSError, ValueError, RuntimeError) as exc:
            error = str(exc)
        finally:
            self.events.put(("end", error))

    def stop(self) -> None:
        if self.running:
            self.stop_event.set()
            self.stop_button.state(["disabled"])
            self.state.set("Stopping…")

    def poll(self) -> None:
        dirty = False
        while True:
            try:
                kind, value = self.events.get_nowait()
            except queue.Empty:
                break
            if kind == "start":
                self.settings = value
                self.status.set(f"Endpoint  {value.endpoint}")
            elif kind == "sample":
                self.samples.append(value)
                label = STATUS_LABEL[value.status]
                result = f"{label} · {value.detail}" if value.detail else label
                item = self.table.insert("", "end", values=(
                    value.number, value.at.astimezone().strftime("%H:%M:%S"),
                    duration(value.rtt_ms), result,
                ))
                self.table.see(item)
                dirty = True
            elif kind == "end":
                self.running = False
                if value:
                    self.state.set("Error")
                    self.status.set(value)
                else:
                    done = len(self.samples) == self.settings.count
                    self.state.set("Complete" if done else "Stopped")
                    self.status.set(
                        f"{self.settings.endpoint}   ·   {len(self.samples)} of "
                        f"{self.settings.count} attempts recorded"
                    )
                self.set_controls()
        if dirty:
            self.refresh()
        self.timer = self.root.after(45, self.poll)

    def refresh(self) -> None:
        summary = summarize(self.samples)
        values = (
            f"{summary.replies} / {summary.attempts}", duration(summary.median_ms),
            duration(summary.p95_ms), duration(summary.max_ms),
        )
        for variable, value in zip(self.metrics, values):
            variable.set(value)
        self.chart.show(self.samples)

    def save(self) -> None:
        if not self.samples or self.running:
            return
        path = filedialog.asksaveasfilename(
            parent=self.root, title="Export measurements", initialfile="tcp-pulse.csv",
            defaultextension=".csv", filetypes=[("CSV files", "*.csv"), ("All files", "*")],
        )
        if path:
            try:
                export_csv(Path(path), self.settings, self.samples)
                self.status.set(f"Saved {len(self.samples)} samples to {Path(path).name}")
            except OSError as exc:
                self.status.set(str(exc))

    def close(self) -> None:
        self.stop_event.set()
        self.root.after_cancel(self.timer)
        self.root.destroy()


def launch() -> None:
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        raise RuntimeError(
            "The desktop app needs a graphical display. "
            "Run the terminal demo with python -m tcp_pulse demo."
        ) from exc
    PulseWindow(root)
    root.mainloop()
