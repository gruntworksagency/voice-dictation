"""Fallback status window, used when the tray dependencies are missing.

The tray icon plus overlay is the primary experience (Slice 3). This window
exists so the app still starts and is usable without pystray/Pillow, rather than
refusing to run. Like the overlay, it is a pure event consumer: it owns no
session state and makes no display decisions of its own.

NOT executed on Windows during development (TASK-315).
"""

from __future__ import annotations

import logging
import tkinter as tk

from .presentation import build_overlay
from .session import SessionState

log = logging.getLogger(__name__)


class StatusWindow:
    """Attaches to the application's existing root; the caller pumps it."""

    def __init__(self, root: tk.Misc, settings, actions: dict) -> None:
        self._settings = settings
        self._state = SessionState.IDLE
        self._detail = ""

        self.window = tk.Toplevel(root)
        self.window.title("Voice Dictation")
        self.window.geometry("420x260")
        self.window.attributes("-topmost", True)
        self.window.protocol("WM_DELETE_WINDOW", actions["quit"])

        self.status_label = tk.Label(
            self.window, text="Status: Ready", font=("Segoe UI", 12, "bold")
        )
        self.status_label.pack(pady=10)

        tk.Label(self.window, text="Last transcription:").pack()
        self.text_box = tk.Text(self.window, height=6, wrap="word")
        self.text_box.pack(fill="both", expand=True, padx=10)

        buttons = tk.Frame(self.window)
        buttons.pack(pady=8)
        for text, key in (
            ("Start / stop", "toggle"),
            ("Cancel", "cancel"),
            ("Copy last", "copy_last"),
            ("Reinsert", "reinsert_last"),
        ):
            tk.Button(buttons, text=text, command=actions[key]).pack(side="left", padx=3)

    def set_state(self, state: SessionState, detail: str = "") -> None:
        self._state = state
        self._detail = detail
        self.refresh()

    def set_level(self, level: float) -> None:
        """Accepted for interface parity with the overlay; this window has no meter."""

    def set_transcript(self, text: str) -> None:
        self.text_box.delete("1.0", "end")
        self.text_box.insert("1.0", text)

    def refresh(self) -> None:
        model = build_overlay(self._state, detail=self._detail)
        label = model.label + (f" - {self._detail}" if self._detail else "")
        self.status_label.config(text=f"Status: {label}", fg=model.color)

    # Interface parity with Overlay, so app.py needs no special cases.
    def show(self) -> None:
        self.window.deiconify()

    def hide(self) -> None:
        """The fallback window is the only surface here, so it never hides."""

    def maybe_hide(self) -> None:
        pass
