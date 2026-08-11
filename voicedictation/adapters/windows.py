"""Windows platform adapters: focus tracking, clipboard, and injection.

WARNING (TASK-315): this module has NOT been executed on Windows. It is the
unvalidated platform surface of Slices 2-3. The logic that decides *whether* to
insert lives in ``voicedictation/insertion.py`` and is tested; this file only
performs the calls. Treat every function here as needing a manual Windows check.

Dependencies are imported lazily and are all optional: ``pywin32`` for focus and
clipboard, ``keyboard`` for key synthesis. Missing packages degrade to a clearly
reported failure rather than an import-time crash.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class WindowTarget:
    """Identity of an insertion target.

    Compared by value, so ``current() == captured`` answers "is the same control
    still focused?". The focused *control* is included, not just the top-level
    window, so switching fields inside one application is also detected.
    """

    hwnd: int
    focus_hwnd: int | None
    title: str
    process_id: int


class WindowsFocusTracker:
    """Implements the FocusTracker port."""

    def _read(self) -> WindowTarget | None:
        try:
            import win32api
            import win32gui
            import win32process
        except ImportError:
            log.debug("pywin32 is not installed; focus verification unavailable")
            return None

        hwnd = win32gui.GetForegroundWindow()
        if not hwnd:
            return None

        focus_hwnd: int | None = None
        try:
            # GUI thread info gives the focused child control, which a plain
            # GetForegroundWindow() call cannot see across threads.
            remote_thread, process_id = win32process.GetWindowThreadProcessId(hwnd)
            current_thread = win32api.GetCurrentThreadId()
            info = None
            try:
                info = win32gui.GetGUIThreadInfo(remote_thread)
            except Exception:
                info = None
            if info is not None:
                focus_hwnd = getattr(info, "hwndFocus", None) or None
            del current_thread
        except Exception as exc:
            log.debug("could not read the focused control: %s", exc)
            process_id = 0

        try:
            title = win32gui.GetWindowText(hwnd)
        except Exception:
            title = ""

        return WindowTarget(
            hwnd=int(hwnd),
            focus_hwnd=int(focus_hwnd) if focus_hwnd else None,
            title=title,
            process_id=int(process_id or 0),
        )

    def capture(self) -> WindowTarget | None:
        return self._read()

    def current(self) -> WindowTarget | None:
        return self._read()

    def restore(self, target: object) -> bool:
        if not isinstance(target, WindowTarget):
            return False
        try:
            import win32gui

            win32gui.SetForegroundWindow(target.hwnd)
            return True
        except Exception as exc:
            log.warning("could not restore focus to %r: %s", target.title, exc)
            return False


class WindowsClipboard:
    """Implements the Clipboard port on top of pyperclip.

    pyperclip handles the CF_UNICODETEXT round-trip, which is what keeps
    non-ASCII text intact -- the prototype's per-character ``keyboard.write``
    was the source of Unicode corruption.
    """

    def get(self) -> str | None:
        import pyperclip

        value = pyperclip.paste()
        return value if value else None

    def set(self, text: str) -> None:
        import pyperclip

        pyperclip.copy(text)


class WindowsInjector:
    """Implements the Injector port.

    Paste is a synthetic Ctrl+V. It is the primary path because the clipboard
    carries the text as one Unicode string: no per-character keystroke mapping,
    no dead-key or layout corruption, and multiline text stays intact.
    """

    #: Windows needs a moment to register the clipboard write before the paste
    #: keystroke is processed, or the target pastes stale contents.
    paste_settle_seconds = 0.05

    #: ``keyboard.send`` only queues the keystrokes; the foreground application
    #: may process Ctrl+V after it returns. Keep the transcript on the clipboard
    #: briefly so TextDelivery cannot restore the previous value too early.
    paste_restore_settle_seconds = 0.15

    def paste(self) -> None:
        import keyboard

        time.sleep(self.paste_settle_seconds)
        keyboard.send("ctrl+v")
        time.sleep(self.paste_restore_settle_seconds)

    def type_text(self, text: str) -> None:
        import keyboard

        keyboard.write(text)

    def undo(self) -> None:
        import keyboard

        keyboard.send("ctrl+z")
