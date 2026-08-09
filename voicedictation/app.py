"""Application wiring: build the adapters, the engine, and the UI, then run.

This module is the only place that knows about all four concerns at once.
"""

from __future__ import annotations

import logging
import sys

from .adapters.audio import PyAudioCapture
from .adapters.output import KeyboardTextOutput
from .adapters.transcriber import WhisperTranscriber
from .engine import SessionEngine

DEFAULT_HOTKEY = "ctrl+windows"

log = logging.getLogger(__name__)


def build_engine(
    *, model: str = "tiny.en", device_index: int | None = None
) -> tuple[SessionEngine, PyAudioCapture]:
    audio = PyAudioCapture(device_index=device_index)
    engine = SessionEngine(
        audio=audio,
        transcriber=WhisperTranscriber(model_name=model),
        output=KeyboardTextOutput(),
    )
    return engine, audio


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s"
    )
    engine, audio = build_engine()
    engine.start()

    try:
        import keyboard

        keyboard.add_hotkey(DEFAULT_HOTKEY, engine.toggle)
        log.info("hotkey registered: %s", DEFAULT_HOTKEY)
    except Exception as exc:
        log.error("failed to register hotkey %s: %s", DEFAULT_HOTKEY, exc)
        engine.shutdown()
        audio.close()
        return 1

    try:
        from .ui import StatusWindow

        StatusWindow(engine).run()
    except KeyboardInterrupt:
        pass
    finally:
        if not engine.shutdown():
            log.warning("session worker did not stop cleanly")
        audio.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
