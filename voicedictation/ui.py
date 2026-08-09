"""Tkinter status window.

Unchanged in purpose from the prototype: Slice 3 of TASK-315 replaces this with
a tray app and overlay. It is kept here so the end-to-end dictation path still
works today, but it is now a pure event consumer -- it never touches audio, the
model, or the session state.
"""

from __future__ import annotations

import tkinter as tk

from .events import Delivered, Failed, Rejected, StateChanged, Transcript
from .session import SessionState

_APPEARANCE: dict[SessionState, tuple[str, str]] = {
    SessionState.IDLE: ("Ready", "green"),
    SessionState.RECORDING: ("Recording...", "red"),
    SessionState.TRANSCRIBING: ("Transcribing...", "orange"),
    SessionState.INSERTING: ("Inserting...", "orange"),
    SessionState.COMPLETE: ("Done", "green"),
    SessionState.CANCELLED: ("Cancelled", "gray"),
    SessionState.ERROR: ("Error", "red"),
}


class StatusWindow:
    def __init__(self, engine, poll_ms: int = 50) -> None:
        self._engine = engine
        self._poll_ms = poll_ms
        self.running = True
        self.last_text = ""

        self.root = tk.Tk()
        self.root.title("Voice Dictation")
        self.root.geometry("400x220")
        self.root.attributes("-topmost", True)
        self.root.protocol("WM_DELETE_WINDOW", self.close)

        self.status_label = tk.Label(
            self.root, text="Status: Loading...", font=("Arial", 12, "bold"), fg="orange"
        )
        self.status_label.pack(pady=10)

        tk.Label(self.root, text="Last transcription:").pack()
        self.text_box = tk.Text(self.root, height=5, wrap="word")
        self.text_box.pack(fill="both", expand=True, padx=10)

        buttons = tk.Frame(self.root)
        buttons.pack(pady=10)
        tk.Button(buttons, text="Copy to Clipboard", command=self.copy_text).pack(
            side="left", padx=4
        )
        tk.Button(buttons, text="Cancel", command=self._engine.cancel).pack(
            side="left", padx=4
        )

    # -- event handling (UI thread) -------------------------------------------

    def _set_status(self, text: str, color: str) -> None:
        self.status_label.config(text=f"Status: {text}", fg=color)

    def _handle(self, event) -> None:
        if isinstance(event, StateChanged):
            label, color = _APPEARANCE.get(event.state, (event.state.value, "black"))
            self._set_status(label, color)
        elif isinstance(event, Transcript):
            self.last_text = event.text
            self.text_box.delete("1.0", "end")
            self.text_box.insert("1.0", event.text)
        elif isinstance(event, Failed):
            self._set_status(event.message[:60], "red")
        elif isinstance(event, Rejected):
            self._set_status(event.reason[:60], "orange")
        elif isinstance(event, Delivered):
            pass  # StateChanged(COMPLETE) already covers this

    def pump(self) -> None:
        """Drain engine events and reschedule. Never blocks."""
        if not self.running:
            return
        for event in self._engine.drain_events():
            self._handle(event)
        self.root.after(self._poll_ms, self.pump)

    def copy_text(self) -> None:
        text = self._engine.last_transcript or self.last_text
        if not text:
            return
        import pyperclip

        pyperclip.copy(text)
        self._set_status("Copied", "green")

    def run(self) -> None:
        self._set_status("Ready", "green")
        self.root.after(self._poll_ms, self.pump)
        self.root.mainloop()

    def close(self) -> None:
        self.running = False
        try:
            self.root.destroy()
        except Exception:
            pass
