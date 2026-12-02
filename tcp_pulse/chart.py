"""A small Tk plot of the most recent probe attempts."""

import math
import tkinter as tk
from typing import Sequence

from .session import Sample

TEAL = "#126458"
INK = "#172b28"
MUTED = "#365d58"
PAPER = "#f6f7f5"
GRID = "#dce4df"
WINDOW = 60


class LatencyChart(tk.Canvas):
    def __init__(self, parent):
        super().__init__(
            parent, background="white", highlightthickness=0, width=320, height=155
        )
        self.samples: Sequence[Sample] = ()
        self.bind("<Configure>", lambda _: self.draw())

    def show(self, samples: Sequence[Sample]) -> None:
        self.samples = samples[-WINDOW:]
        self.draw()

    def draw(self) -> None:
        self.delete("all")
        width, height = self.winfo_width(), self.winfo_height()
        if width < 100 or height < 55:
            return
        left, right, top, bottom = 65, width - 18, 12, height - 23
        peak = max((s.rtt_ms or 0 for s in self.samples), default=0) or 1
        unit = 10 ** math.floor(math.log10(peak))
        ceiling = next(factor * unit for factor in (1, 2, 5, 10) if factor * unit >= peak)
        for index in range(5):
            y = bottom - (bottom - top) * index / 4
            self.create_line(left, y, right, y, fill=GRID)
            self.create_text(
                left - 8, y, text=f"{ceiling * index / 4:.3g}",
                anchor="e", fill=MUTED, font="TkSmallCaptionFont",
            )
        if not self.samples:
            self.create_text(
                (left + right) / 2, (top + bottom) / 2, text="Waiting for samples",
                fill=MUTED, font="TkDefaultFont",
            )
            return

        count = len(self.samples)
        previous = None
        for index, sample in enumerate(self.samples):
            x = left + (right - left) * index / max(1, count - 1)
            if sample.rtt_ms is None:
                # Break the line across failures and mark the failed attempt on the axis.
                self.create_line(x - 3, bottom - 6, x + 3, bottom, fill="#94583b", width=2)
                self.create_line(x - 3, bottom, x + 3, bottom - 6, fill="#94583b", width=2)
                previous = None
                continue
            y = bottom - (bottom - top) * sample.rtt_ms / ceiling
            if previous is not None:
                self.create_line(*previous, x, y, fill=TEAL, width=2)
            radius = 3.5 if index == count - 1 else 2
            self.create_oval(x - radius, y - radius, x + radius, y + radius, fill=TEAL, outline="")
            previous = (x, y)

        self.create_text(left, bottom + 12, text=f"#{self.samples[0].number}", fill=MUTED)
        if count > 1:
            self.create_text(right, bottom + 12, text=f"#{self.samples[-1].number}", fill=MUTED)
