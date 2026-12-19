"""Run slow work (network calls) off Blender's main thread.

Rule: the function given to a Job must never touch ``bpy``. It receives plain
values and returns plain values; the operator picks up the result on the main
thread by polling ``job.done``.
"""

from __future__ import annotations

import threading
from typing import Any, Callable


class Job:
    def __init__(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> None:
        self._fn = fn
        self._args = args
        self._kwargs = kwargs
        self._result: Any = None
        self._error: BaseException | None = None
        self._finished = threading.Event()
        self._thread = threading.Thread(target=self._run, name="matgen-job", daemon=True)

    def start(self) -> "Job":
        self._thread.start()
        return self

    def _run(self) -> None:
        try:
            self._result = self._fn(*self._args, **self._kwargs)
        except BaseException as exc:  # handed to the main thread via result()
            self._error = exc
        finally:
            self._finished.set()

    @property
    def done(self) -> bool:
        return self._finished.is_set()

    def result(self) -> Any:
        """Return the function's result, or re-raise its exception. Call only when done."""
        if not self.done:
            raise RuntimeError("Job is still running.")
        if self._error is not None:
            raise self._error
        return self._result
