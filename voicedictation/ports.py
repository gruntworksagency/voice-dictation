"""Explicit interfaces separating audio, transcription, output, and UI concerns.

TASK-315. These are structural (duck-typed) contracts: adapters do not need to
subclass anything, and tests substitute fakes freely. Keeping them here means the
session engine never imports pyaudio, whisper, keyboard, win32, or tkinter.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable


@runtime_checkable
class AudioCapture(Protocol):
    """Owns the microphone stream. All methods must be idempotent and safe to
    call from the engine's worker thread only."""

    def start(self) -> None:
        """Open the input stream and begin buffering frames.

        Raises on device failure; the engine turns that into an error state.
        """

    def read_chunk(self) -> bytes | None:
        """Return the next buffered chunk, or None once the stream has ended.

        Must block for at most a short interval so cancellation stays responsive.
        """

    def stop(self) -> bytes:
        """Stop capture, release the device, and return the captured PCM bytes.

        Must be safe to call when start() failed or was never called.
        """


@runtime_checkable
class Transcriber(Protocol):
    """Turns captured PCM audio into text. May be slow; never called on the UI thread."""

    def transcribe(self, pcm: bytes, prompt: str | None = None) -> str:
        """``prompt`` carries personal-dictionary terms for models that support
        biasing. Implementations that cannot use it must ignore it."""


@runtime_checkable
class TextOutput(Protocol):
    """Delivers a finished transcript to the user's focused application."""

    def prepare(self) -> None:
        """Called the moment recording starts, before any product UI can steal
        focus, so the intended insertion target can be captured."""

    def deliver(self, text: str) -> None:
        """Insert the text, or raise. Raising must leave the transcript intact."""


@runtime_checkable
class FocusTracker(Protocol):
    """Knows which window/control the user was typing into (Slice 2)."""

    def capture(self) -> object | None:
        """Snapshot the current foreground target, or None if it cannot be read."""

    def current(self) -> object | None:
        """The foreground target right now."""

    def restore(self, target: object) -> bool:
        """Bring ``target`` back to the foreground. Returns success."""


@runtime_checkable
class Clipboard(Protocol):
    def get(self) -> str | None:
        """Current clipboard text, or None if it is empty or not text."""

    def set(self, text: str) -> None:
        ...


@runtime_checkable
class Injector(Protocol):
    """Puts text into the focused control."""

    def paste(self) -> None:
        """Trigger a Unicode-safe paste of the current clipboard contents."""

    def type_text(self, text: str) -> None:
        """Fallback: synthesise keystrokes."""

    def undo(self) -> None:
        """Ask the focused application to undo its last edit (Ctrl+Z)."""


@runtime_checkable
class EventSink(Protocol):
    """Receives session events. Called on the UI thread by drain_events()."""

    def on_event(self, event: object) -> None:
        ...
