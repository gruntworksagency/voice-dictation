"""Local-first voice dictation.

Module boundaries (TASK-315 Slice 1):

- ``session``  -- the sole owner of session state transitions (pure, no threads)
- ``events``   -- value objects crossing the UI/worker thread boundary
- ``ports``    -- interfaces for audio, transcription, and text delivery
- ``engine``   -- the worker thread that drives a session through those ports
- ``adapters`` -- the only modules importing pyaudio / whisper / keyboard
- ``ui``       -- presentation; consumes events, owns no session state
- ``app``      -- wiring and entry point
"""

from .engine import SessionEngine
from .events import Command
from .session import SessionMachine, SessionState, Trigger

__all__ = ["SessionEngine", "SessionMachine", "SessionState", "Trigger", "Command"]
