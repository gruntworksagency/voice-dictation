"""Slice 3: the system-tray icon.

NOT executed on Windows during development (TASK-315).

pystray is optional: when it is missing the application falls back to the legacy
status window rather than refusing to start.
"""

from __future__ import annotations

import logging

from .session import SessionState

log = logging.getLogger(__name__)

_ICON_COLORS = {
    SessionState.IDLE: (110, 110, 110),
    SessionState.RECORDING: (198, 40, 40),
    SessionState.TRANSCRIBING: (239, 108, 0),
    SessionState.INSERTING: (239, 108, 0),
    SessionState.COMPLETE: (46, 125, 50),
    SessionState.CANCELLED: (110, 110, 110),
    SessionState.ERROR: (198, 40, 40),
}


def available() -> bool:
    """True when the optional tray dependencies are installed."""
    from importlib.util import find_spec

    return all(find_spec(name) is not None for name in ("pystray", "PIL"))


def _icon_image(state: SessionState):
    from PIL import Image, ImageDraw

    size = 64
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.ellipse((8, 8, size - 8, size - 8), fill=_ICON_COLORS[state])
    return image


class TrayIcon:
    """Runs the tray icon on its own thread; all callbacks are marshalled back
    to the UI thread by the caller."""

    def __init__(self, actions: dict[str, callable], *, title: str = "Voice Dictation"):
        import pystray

        self._title = title
        self._actions = actions
        self._state = SessionState.IDLE
        self._icon = pystray.Icon(
            "voice-dictation",
            _icon_image(SessionState.IDLE),
            title,
            menu=pystray.Menu(
                pystray.MenuItem("Start / stop dictation", actions["toggle"], default=True),
                pystray.MenuItem("Cancel", actions["cancel"]),
                pystray.MenuItem("Show recorder", actions["show_overlay"]),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("Copy last transcript", actions["copy_last"]),
                pystray.MenuItem("Reinsert last transcript", actions["reinsert_last"]),
                pystray.MenuItem("Undo last insertion", actions["undo_last"]),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("Dictionary & snippets...", actions["open_vocabulary"]),
                pystray.MenuItem("Settings...", actions["open_settings"]),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("Quit", actions["quit"]),
            ),
        )

    def set_state(self, state: SessionState, detail: str = "") -> None:
        if state == self._state and not detail:
            return
        self._state = state
        try:
            self._icon.icon = _icon_image(state)
            self._icon.title = f"{self._title} - {detail or state.value}"
        except Exception as exc:
            log.debug("could not update the tray icon: %s", exc)

    def notify(self, message: str, title: str = "Voice Dictation") -> None:
        try:
            self._icon.notify(message, title)
        except Exception as exc:
            log.debug("tray notification unavailable: %s", exc)

    def run_detached(self) -> None:
        self._icon.run_detached()

    def stop(self) -> None:
        try:
            self._icon.stop()
        except Exception:
            pass
