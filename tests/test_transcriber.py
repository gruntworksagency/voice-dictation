"""Production Whisper adapter contract tests."""

import sys
from types import SimpleNamespace

from voicedictation.adapters.transcriber import WhisperTranscriber


class FakeWhisperModel:
    def __init__(self):
        self.calls = []

    def transcribe(self, samples, **options):
        self.calls.append((samples, options))
        return {"text": "  GitHub  "}


class FakeSamples:
    size = 1

    def astype(self, _dtype):
        return self

    def __truediv__(self, _value):
        return self


def test_personal_vocabulary_prompt_is_forwarded_to_whisper(monkeypatch):
    samples = FakeSamples()
    fake_numpy = SimpleNamespace(
        int16=object(),
        float32=object(),
        frombuffer=lambda _pcm, dtype: samples,
    )
    monkeypatch.setitem(sys.modules, "numpy", fake_numpy)

    adapter = WhisperTranscriber(model_name="tiny.en", language="en")
    model = FakeWhisperModel()
    adapter._model = model

    result = adapter.transcribe(b"\x01\x00", prompt="GitHub, Gruntworks")

    assert result == "GitHub"
    assert len(model.calls) == 1
    _samples, options = model.calls[0]
    assert options == {
        "language": "en",
        "initial_prompt": "GitHub, Gruntworks",
    }
