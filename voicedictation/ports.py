"""Explicit interfaces separating audio, transcription, output, and UI concerns.

Slice 1 of TASK-315. These are structural (duck-typed) contracts: adapters do not
need to subclass anything, and tests substitute fakes freely. Keeping them here
means the session engine never imports pyaudio, whisper, keyboard, or tkinter.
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

    def transcribe(self, pcm: bytes) -> str:
        ...


@runtime_checkable
class TextOutput(Protocol):
    """Delivers a finished transcript to the user's focused application.

    Slice 2 replaces the implementation with a focus-verifying, Unicode-safe
    adapter; the engine contract does not change.
    """

    def deliver(self, text: str) -> None:
        ...


@runtime_checkable
class EventSink(Protocol):
    """Receives session events. Called on the UI thread by drain_events()."""

    def on_event(self, event: object) -> None:
        ...
