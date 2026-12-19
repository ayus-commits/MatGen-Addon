"""Progress reporting and cancelling between the worker thread and Blender's UI.

The worker (a provider) writes ``stage`` and ``fraction``; the operator reads
them on a timer and shows them in the panel. The operator sets ``cancelled``
when the user presses Cancel or Esc; providers that can stop early check it.
Plain attribute writes are atomic in CPython, so no lock is needed.
"""

from __future__ import annotations

import threading
import time

from .errors import ProviderError


class Cancelled(ProviderError):
    """The user cancelled the generation."""


class Progress:
    def __init__(self) -> None:
        self.stage = "Starting"
        self.fraction: float | None = None  # 0..1 when known, else None (time-based only)
        self.started = time.monotonic()
        self._cancelled = threading.Event()

    def set(self, stage: str, fraction: float | None = None) -> None:
        self.stage = stage
        self.fraction = None if fraction is None else max(0.0, min(1.0, float(fraction)))

    def cancel(self) -> None:
        self._cancelled.set()

    @property
    def cancelled(self) -> bool:
        return self._cancelled.is_set()

    def raise_if_cancelled(self) -> None:
        if self.cancelled:
            raise Cancelled("Cancelled.")

    @property
    def elapsed(self) -> float:
        return time.monotonic() - self.started

    def describe(self) -> str:
        """One line for the panel, e.g. 'Generating 45% · 12s'."""
        pct = f" {round(self.fraction * 100)}%" if self.fraction is not None else ""
        return f"{self.stage}{pct} · {int(self.elapsed)}s"


def report(progress: Progress | None, stage: str, fraction: float | None = None) -> None:
    """Helper for providers: report if someone is listening."""
    if progress is not None:
        progress.set(stage, fraction)
