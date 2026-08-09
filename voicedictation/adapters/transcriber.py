"""Whisper transcription."""

from __future__ import annotations

DEFAULT_MODEL = "tiny.en"
DEFAULT_LANGUAGE = "en"


class WhisperTranscriber:
    """Implements the Transcriber port.

    The model is loaded lazily on the worker thread so importing this module --
    and starting the UI -- never blocks on a multi-hundred-megabyte load.
    """

    def __init__(
        self, model_name: str = DEFAULT_MODEL, language: str = DEFAULT_LANGUAGE
    ) -> None:
        self._model_name = model_name
        self._language = language
        self._model = None

    def load(self):
        if self._model is None:
            import whisper

            self._model = whisper.load_model(self._model_name)
        return self._model

    def transcribe(self, pcm: bytes, prompt: str | None = None) -> str:
        import numpy as np

        if not pcm:
            return ""
        model = self.load()
        samples = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
        if samples.size == 0:
            return ""
        options = {"language": self._language}
        if prompt:
            # openai-whisper names its vocabulary/context hint `initial_prompt`.
            options["initial_prompt"] = prompt
        result = model.transcribe(samples, **options)
        return str(result.get("text", "")).strip()
