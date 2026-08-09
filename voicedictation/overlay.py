"""Slice 3: the compact movable overlay.

NOT executed on Windows during development (TASK-315). All display decisions come
from ``presentation.build_overlay``, which is tested; this file only draws them.

The overlay is deliberately small, borderless, always-on-top, and click-through
for dragging only -- it must never cover the field the user is dictating into.
"""

from __future__ import annotations

import logging
import time
import tkinter as tk

from .presentation import build_overlay
from .session import SessionState

log = logging.getLogger(__name__)

WIDTH = 240
HEIGHT = 64
#: How long a terminal state stays on screen before the overlay hides itself.
LINGER_SECONDS = 2.0


class Overlay:
    def __init__(self, root: tk.Misc, settings, *, on_move=None) -> None:
        self._settings = settings
        self._on_move = on_move
        self._state = SessionState.IDLE
        self._started_at: float | None = None
        self._level = 0.0
        self._detail = ""
        self._drag_origin: tuple[int, int] | None = None

        self.window = tk.Toplevel(root)
        self.window.overrideredirect(True)  # no title bar
        self.window.attributes("-topmost", True)
        self.window.withdraw()

        self.frame = tk.Frame(self.window, padx=10, pady=8)
        self.frame.pack(fill="both", expand=True)

        self.label = tk.Label(self.frame, font=("Segoe UI", 11, "bold"), anchor="w")
        self.label.pack(fill="x")

        self.meter = tk.Label(self.frame, font=("Consolas", 9), anchor="w")
        self.meter.pack(fill="x")

        self.detail_label = tk.Label(self.frame, font=("Segoe UI", 8), anchor="w")
        self.detail_label.pack(fill="x")

        for widget in (self.window, self.frame, self.label, self.meter, self.detail_label):
            widget.bind("<Button-1>", self._begin_drag)
            widget.bind("<B1-Motion>", self._drag)

        self._place()

    # -- geometry --------------------------------------------------------------

    def _place(self) -> None:
        x = self._settings.overlay_x
        y = self._settings.overlay_y
        if x is None or y is None:
            screen_w = self.window.winfo_screenwidth()
            screen_h = self.window.winfo_screenheight()
            x = screen_w - WIDTH - 24
            y = screen_h - HEIGHT - 96  # above the taskbar
        self.window.geometry(f"{WIDTH}x{HEIGHT}+{int(x)}+{int(y)}")

    def _begin_drag(self, event) -> None:
        self._drag_origin = (event.x_root, event.y_root)

    def _drag(self, event) -> None:
        if self._drag_origin is None:
            return
        dx = event.x_root - self._drag_origin[0]
        dy = event.y_root - self._drag_origin[1]
        x = self.window.winfo_x() + dx
        y = self.window.winfo_y() + dy
        self.window.geometry(f"{WIDTH}x{HEIGHT}+{x}+{y}")
        self._drag_origin = (event.x_root, event.y_root)
        if self._on_move is not None:
            self._on_move(x, y)

    # -- state -----------------------------------------------------------------

    def set_state(self, state: SessionState, detail: str = "") -> None:
        self._state = state
        self._detail = detail
        if state is SessionState.RECORDING:
            self._started_at = time.monotonic()
            self._level = 0.0
        self.show()
        self.refresh()

    def set_level(self, level: float) -> None:
        self._level = level

    def refresh(self) -> None:
        """Redraw. Called on the UI tick so the timer and meter stay live."""
        elapsed = (
            time.monotonic() - self._started_at
            if self._started_at is not None and self._state is SessionState.RECORDING
            else None
        )
        model = build_overlay(
            self._state,
            elapsed=elapsed,
            level=self._level,
            microphone=self._settings.microphone_name or "Default microphone",
            mode="Toggle",
            detail=self._detail,
            theme=self._resolved_theme(),
        )
        self.frame.configure(background=model.background)
        self.label.configure(
            text=model.label
            + (f"  {model.elapsed}" if model.elapsed else ""),
            fg=model.color,
            background=model.background,
        )
        self.meter.configure(
            text=("█" * model.bars).ljust(12, "·")
            if self._state is SessionState.RECORDING
            else "",
            fg=model.color,
            background=model.background,
        )
        self.detail_label.configure(
            text=model.detail, fg=model.color, background=model.background
        )
        # Screen readers announce this rather than inferring meaning from colour.
        try:
            self.window.title(model.accessible_text)
        except Exception:
            pass

    def _resolved_theme(self) -> str:
        theme = getattr(self._settings, "theme", "system")
        if theme in ("light", "dark"):
            return theme
        return detect_windows_theme()

    def show(self) -> None:
        if self._settings.overlay_enabled:
            self.window.deiconify()

    def hide(self) -> None:
        self.window.withdraw()

    def maybe_hide(self) -> None:
        """Hide once a terminal state has been visible long enough to read."""
        if self._state in (SessionState.COMPLETE, SessionState.CANCELLED):
            self.hide()


def detect_windows_theme() -> str:
    """Follow the Windows app appearance setting; default to light."""
    try:
        import winreg

        key_path = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
            value, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
            return "light" if value else "dark"
    except Exception:
        return "light"
