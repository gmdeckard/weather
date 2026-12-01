"""Run blocking work off the main loop without freezing the interface."""
from __future__ import annotations

import threading
from typing import Callable

from gi.repository import GLib


def run(work: Callable, on_success: Callable, on_error: Callable) -> None:
    """Call `work()` on a worker thread, then dispatch back to the UI thread."""

    def worker() -> None:
        try:
            result = work()
        except Exception as exc:  # surfaced to the user, never swallowed
            GLib.idle_add(on_error, exc, priority=GLib.PRIORITY_DEFAULT)
            return
        GLib.idle_add(on_success, result, priority=GLib.PRIORITY_DEFAULT)

    threading.Thread(target=worker, daemon=True).start()
