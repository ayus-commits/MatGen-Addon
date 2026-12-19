"""What the running generation is doing, kept outside Blender's data on purpose.

This used to live in scene properties, but Ctrl+Z restores scene data. Pressing
Ctrl+Z during a generation then rewound "is running" to False while the job
carried on, so the panel lost its progress bar and a second run could start.
Plain Python state isn't touched by undo, and it isn't saved in the .blend
either, which is right for something that only exists while Blender runs.
"""

from __future__ import annotations


class RunState:
    def __init__(self) -> None:
        self.running = False
        self.status = ""  # last message for the panel: progress, result or error
        self.progress = -1.0  # 0..1 while generating, -1 when unknown
        self.cancel_requested = False

    def start(self, status: str) -> None:
        self.running, self.status, self.progress, self.cancel_requested = True, status, -1.0, False

    def stop(self) -> None:
        self.running, self.progress, self.cancel_requested = False, -1.0, False


state = RunState()
