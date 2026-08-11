"""Slice 2: reliable text insertion.

All of the decision-making lives here and is platform-free; the Windows API calls
sit behind the FocusTracker / Clipboard / Injector ports. That is what makes the
hard parts -- focus verification, clipboard restoration, fallback ordering --
testable without Windows.

Guarantees:

- The insertion target is captured when recording starts, before the product UI
  can steal focus.
- If focus has moved to a different application by delivery time, nothing is
  typed. The user is told and offered copy/reinsert instead.
- Paste is the primary path (Unicode- and multiline-safe, and not subject to
  per-character keystroke corruption); synthetic typing is the fallback.
- The previous clipboard contents are restored when it is safe to do so.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, field
from enum import Enum

log = logging.getLogger(__name__)


class InsertionMethod(str, Enum):
    PASTE = "paste"
    TYPED = "typed"
    CLIPBOARD_ONLY = "clipboard_only"


class FocusChanged(Exception):
    """Raised when the foreground window is not the one dictation started in.

    Never downgraded to a warning: typing into an unintended application is the
    one failure mode this whole module exists to prevent.
    """


class InsertionFailed(Exception):
    """Insertion could not be completed or verified."""


@dataclass
class InsertionResult:
    method: InsertionMethod
    clipboard_restored: bool
    #: Human-readable notes surfaced to the user (e.g. why a fallback was used).
    notes: list[str] = field(default_factory=list)


@dataclass
class TranscriptRecord:
    """The recoverable last transcript. Survives failed insertion by design."""

    text: str
    #: Text as the model produced it, before dictionary/snippet processing.
    raw: str | None = None
    inserted: bool = False
    method: InsertionMethod | None = None


class TextDelivery:
    """Implements the TextOutput port.

    Ordering matters and is deliberate:

    1. Verify the target still has focus (else refuse).
    2. Save the user's clipboard.
    3. Put the transcript on the clipboard and paste.
    4. On paste failure, fall back to synthetic typing.
    5. On typing failure, leave the transcript on the clipboard and raise, so the
       user keeps their words even though delivery failed.
    6. Restore the clipboard only when the transcript is not the fallback copy
       the user still needs.
    """

    def __init__(
        self,
        focus: FocusTrackerLike,
        clipboard: ClipboardLike,
        injector: InjectorLike,
        *,
        restore_clipboard: bool = True,
        require_focus_match: bool = True,
    ) -> None:
        self._focus = focus
        self._clipboard = clipboard
        self._injector = injector
        self._restore_clipboard = restore_clipboard
        self._require_focus_match = require_focus_match

        self._target: object | None = None
        self.last: TranscriptRecord | None = None
        self.last_result: InsertionResult | None = None
        # UI clipboard actions (including history copy) can race the worker's
        # paste-and-restore sequence. Keep each clipboard transaction atomic.
        self._clipboard_lock = threading.RLock()

    # -- TextOutput port -------------------------------------------------------

    def prepare(self) -> None:
        """Capture the intended target at the start of recording."""
        try:
            self._target = self._focus.capture()
        except Exception as exc:
            log.warning("could not capture the insertion target: %s", exc)
            self._target = None

    def deliver(self, text: str) -> None:
        with self._clipboard_lock:
            self.last = TranscriptRecord(text=text)
            result = self._insert(text)
            self.last.inserted = True
            self.last.method = result.method
            self.last_result = result

    # -- explicit user actions (Slice 2 recovery paths) ------------------------

    def copy_last(self) -> str | None:
        """Put the last transcript back on the clipboard."""
        with self._clipboard_lock:
            if self.last is None:
                return None
            self._clipboard.set(self.last.text)
            return self.last.text

    def copy_text(self, text: str) -> str:
        """Copy an explicit transcript without racing insertion restoration."""
        with self._clipboard_lock:
            self._clipboard.set(text)
        return text

    def reinsert_last(self) -> InsertionResult:
        """Deliver the last transcript into whatever has focus *now*.

        The user has explicitly asked for this, so the recorded target is
        refreshed rather than enforced -- an explicit request is consent.
        """
        with self._clipboard_lock:
            if self.last is None:
                raise InsertionFailed("there is no transcript to reinsert")
            self._target = self._safe_current()
            result = self._insert(self.last.text)
            self.last.inserted = True
            self.last.method = result.method
            self.last_result = result
            return result

    def undo_last(self) -> bool:
        """Best-effort immediate undo of the last insertion.

        Only offered for insertions we actually performed, and only via the
        target application's own undo -- we never delete text by synthesising
        backspaces, which would eat the user's pre-existing content if the
        insertion silently failed.
        """
        if self.last is None or not self.last.inserted:
            return False
        if not self._focus_matches():
            return False
        try:
            self._injector.undo()
        except Exception as exc:
            log.warning("undo failed: %s", exc)
            return False
        self.last.inserted = False
        return True

    # -- internals -------------------------------------------------------------

    def _safe_current(self) -> object | None:
        try:
            return self._focus.current()
        except Exception as exc:
            log.warning("could not read the foreground window: %s", exc)
            return None

    def _focus_matches(self) -> bool:
        """True when it is safe to inject into the foreground window.

        An unreadable target is treated as a match only when focus enforcement is
        switched off; otherwise unknown means unsafe.
        """
        if not self._require_focus_match:
            return True
        if self._target is None:
            return False
        return self._safe_current() == self._target

    def _insert(self, text: str) -> InsertionResult:
        notes: list[str] = []

        if not self._focus_matches():
            # Preserve the words on the clipboard so the refusal is recoverable.
            saved_ok = self._try_set_clipboard(text)
            if saved_ok:
                notes.append("transcript copied to the clipboard")
            raise FocusChanged(
                "the focused application changed during dictation; nothing was "
                "typed. Use paste, or 'reinsert last transcript'."
            )

        previous = self._read_clipboard()

        if not self._try_set_clipboard(text):
            # No clipboard: typing is the only remaining route.
            notes.append("clipboard unavailable; typed directly")
            self._type_or_fail(text)
            return InsertionResult(InsertionMethod.TYPED, False, notes)

        try:
            self._injector.paste()
            method = InsertionMethod.PASTE
        except Exception as exc:
            log.warning("paste failed, falling back to typing: %s", exc)
            notes.append(f"paste failed ({exc}); typed instead")
            try:
                self._type_or_fail(text)
                method = InsertionMethod.TYPED
            except InsertionFailed:
                # Leave the transcript on the clipboard: it is the user's only
                # copy, so restoring the old contents here would destroy it.
                notes.append("transcript left on the clipboard for manual paste")
                self.last_result = InsertionResult(
                    InsertionMethod.CLIPBOARD_ONLY, False, notes
                )
                raise

        restored = False
        if self._restore_clipboard and previous is not None:
            restored = self._try_set_clipboard(previous)
            if not restored:
                notes.append("could not restore the previous clipboard contents")
        return InsertionResult(method, restored, notes)

    def _type_or_fail(self, text: str) -> None:
        try:
            self._injector.type_text(text)
        except Exception as exc:
            raise InsertionFailed(f"could not insert text: {exc}") from exc

    def _read_clipboard(self) -> str | None:
        try:
            return self._clipboard.get()
        except Exception as exc:
            log.warning("could not read the clipboard: %s", exc)
            return None

    def _try_set_clipboard(self, text: str) -> bool:
        try:
            self._clipboard.set(text)
            return True
        except Exception as exc:
            log.warning("could not write to the clipboard: %s", exc)
            return False


# Structural aliases: documentation only, no runtime coupling.
FocusTrackerLike = object
ClipboardLike = object
InjectorLike = object
