"""Commands into the session engine and events out of it.

Both directions cross a thread boundary, so everything here is a frozen value
object: nothing shared is mutable.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from .session import SessionState, Trigger


class Command(str, Enum):
    """Intent from the hotkey/UI layer. The engine -- not the caller -- decides
    what a given intent means in the current state."""

    TOGGLE = "toggle"
    START = "start"
    STOP = "stop"
    CANCEL = "cancel"
    SHUTDOWN = "shutdown"


@dataclass(frozen=True)
class StateChanged:
    state: SessionState
    session_id: int


@dataclass(frozen=True)
class Transcript:
    """A finished transcript. Emitted before delivery is attempted so the text is
    recoverable even if insertion then fails."""

    text: str
    session_id: int
    #: The model's output before dictionary/snippet processing. Kept so the user
    #: can see what changed and revert to the raw transcript (Slice 4).
    raw: str | None = None
    #: Transformations that fired, in application order.
    applied: tuple = ()


@dataclass(frozen=True)
class Level:
    """Input level while recording, for the overlay's meter. Emitted
    periodically rather than per chunk to keep the event queue light."""

    rms: float
    session_id: int


@dataclass(frozen=True)
class Delivered:
    text: str
    session_id: int


@dataclass(frozen=True)
class Failed:
    message: str
    session_id: int
    #: Set when the transcript survived a failed delivery, so the UI can offer
    #: copy/reinsert instead of losing the user's speech.
    text: str | None = None


@dataclass(frozen=True)
class Rejected:
    """An input that was not legal right now. Emitted rather than dropped so the
    user always gets feedback for a keypress."""

    trigger: Trigger
    state: SessionState
    reason: str
