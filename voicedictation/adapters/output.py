"""Text delivery.

Slice 1 preserves the prototype's behaviour (clipboard copy plus keystroke
injection) behind the TextOutput port. Slice 2 of TASK-315 replaces the body of
deliver() with focus verification, a Unicode-safe paste path, and clipboard
restoration -- without the engine changing at all.
"""

from __future__ import annotations

import logging

log = logging.getLogger(__name__)


class KeyboardTextOutput:
    """Implements the TextOutput port."""

    def deliver(self, text: str) -> None:
        import keyboard
        import pyperclip

        # Clipboard first: if typing fails, the transcript is still recoverable.
        try:
            pyperclip.copy(text)
        except Exception as exc:
            log.warning("clipboard copy failed: %s", exc)
        keyboard.write(text)


class ClipboardOnlyOutput:
    """Fallback delivery for environments where injection is not permitted."""

    def deliver(self, text: str) -> None:
        import pyperclip

        pyperclip.copy(text)
