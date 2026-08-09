"""PyAudio microphone capture."""

from __future__ import annotations

import logging

CHUNK = 1024
CHANNELS = 1
RATE = 16000

log = logging.getLogger(__name__)


class PyAudioCapture:
    """Implements the AudioCapture port.

    The engine's worker thread is the only caller, so no locking is needed: the
    old shared-boolean handshake between the polling loop and a second recording
    thread is gone entirely.
    """

    def __init__(self, device_index: int | None = None) -> None:
        self._device_index = device_index
        self._pyaudio = None
        self._stream = None
        self._frames: list[bytes] = []

    def _ensure_pyaudio(self):
        if self._pyaudio is None:
            import pyaudio

            self._pyaudio = pyaudio.PyAudio()
        return self._pyaudio

    def start(self) -> None:
        import pyaudio

        audio = self._ensure_pyaudio()
        self._frames = []
        self._stream = audio.open(
            format=pyaudio.paInt16,
            channels=CHANNELS,
            rate=RATE,
            input=True,
            input_device_index=self._device_index,
            frames_per_buffer=CHUNK,
        )

    def read_chunk(self) -> bytes | None:
        stream = self._stream
        if stream is None:
            return None
        try:
            data = stream.read(CHUNK, exception_on_overflow=False)
        except OSError as exc:  # stream closed underneath us
            log.debug("audio read ended: %s", exc)
            return None
        self._frames.append(data)
        return data

    def stop(self) -> bytes:
        """Idempotent: safe when start() failed or was never called."""
        stream, self._stream = self._stream, None
        if stream is not None:
            try:
                if stream.is_active():
                    stream.stop_stream()
                stream.close()
            except Exception as exc:
                log.warning("error closing audio stream: %s", exc)
        frames, self._frames = self._frames, []
        return b"".join(frames)

    def close(self) -> None:
        self.stop()
        if self._pyaudio is not None:
            try:
                self._pyaudio.terminate()
            finally:
                self._pyaudio = None
