"""Deterministic stand-ins for the audio, transcription, and output ports."""

from __future__ import annotations

import threading
import time


class FakeAudio:
    """Emits chunks until released, so tests control recording length exactly."""

    def __init__(self, chunk: bytes = b"\x01\x02", fail_on_start: Exception | None = None):
        self._chunk = chunk
        self._fail_on_start = fail_on_start
        self.started = 0
        self.stopped = 0
        self.open = False
        self.max_chunks: int | None = None
        self._emitted = 0

    def start(self) -> None:
        self.started += 1
        self._emitted = 0
        if self._fail_on_start is not None:
            raise self._fail_on_start
        self.open = True

    def read_chunk(self) -> bytes | None:
        if self.max_chunks is not None and self._emitted >= self.max_chunks:
            return None
        # Real capture blocks for roughly a buffer's duration; mimic that so the
        # engine's recording loop is paced the same way it is in production.
        time.sleep(0.005)
        self._emitted += 1
        return self._chunk

    def stop(self) -> bytes:
        self.stopped += 1
        self.open = False
        return self._chunk * self._emitted


class FakeTranscriber:
    """Records concurrent entries so overlapping inference is detectable."""

    def __init__(self, text: str = "hello world", error: Exception | None = None):
        self.text = text
        self.error = error
        self.calls = 0
        self.max_concurrent = 0
        self._active = 0
        self._lock = threading.Lock()
        self.gate: threading.Event | None = None
        self.last_prompt: str | None = None

    def transcribe(self, pcm: bytes, prompt: str | None = None) -> str:
        self.last_prompt = prompt
        with self._lock:
            self.calls += 1
            self._active += 1
            self.max_concurrent = max(self.max_concurrent, self._active)
        try:
            if self.gate is not None:
                self.gate.wait(timeout=5)
            if self.error is not None:
                raise self.error
            return self.text
        finally:
            with self._lock:
                self._active -= 1


class FakeOutput:
    def __init__(self, error: Exception | None = None):
        self.error = error
        self.delivered: list[str] = []
        self.prepared = 0

    def prepare(self) -> None:
        self.prepared += 1

    def deliver(self, text: str) -> None:
        if self.error is not None:
            raise self.error
        self.delivered.append(text)
