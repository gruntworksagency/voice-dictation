"""The single authoritative session state machine.

Nothing else in the application is allowed to decide what state a dictation
session is in. The machine is pure: it holds no threads, no audio, and no clock,
so every valid and invalid transition is directly unit-testable.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class SessionState(str, Enum):
    IDLE = "idle"
    RECORDING = "recording"
    TRANSCRIBING = "transcribing"
    INSERTING = "inserting"
    COMPLETE = "complete"
    CANCELLED = "cancelled"
    ERROR = "error"


class Trigger(str, Enum):
    """Every input that can move a session. Hotkeys map onto these, never onto
    state assignments."""

    START = "start"
    STOP = "stop"
    TRANSCRIBED = "transcribed"
    INSERTED = "inserted"
    CANCEL = "cancel"
    FAIL = "fail"
    RESET = "reset"


#: The complete transition table. Any (state, trigger) pair absent from this map
#: is invalid by definition -- there is no implicit fallback.
_TRANSITIONS: dict[tuple[SessionState, Trigger], SessionState] = {
    (SessionState.IDLE, Trigger.START): SessionState.RECORDING,
    (SessionState.RECORDING, Trigger.STOP): SessionState.TRANSCRIBING,
    (SessionState.RECORDING, Trigger.CANCEL): SessionState.CANCELLED,
    (SessionState.RECORDING, Trigger.FAIL): SessionState.ERROR,
    (SessionState.TRANSCRIBING, Trigger.TRANSCRIBED): SessionState.INSERTING,
    (SessionState.TRANSCRIBING, Trigger.CANCEL): SessionState.CANCELLED,
    (SessionState.TRANSCRIBING, Trigger.FAIL): SessionState.ERROR,
    (SessionState.INSERTING, Trigger.INSERTED): SessionState.COMPLETE,
    (SessionState.INSERTING, Trigger.FAIL): SessionState.ERROR,
    # Terminal states settle back to idle so the next hotkey starts clean.
    (SessionState.COMPLETE, Trigger.RESET): SessionState.IDLE,
    (SessionState.CANCELLED, Trigger.RESET): SessionState.IDLE,
    (SessionState.ERROR, Trigger.RESET): SessionState.IDLE,
}

TERMINAL_STATES = frozenset(
    {SessionState.COMPLETE, SessionState.CANCELLED, SessionState.ERROR}
)

#: States where a worker is doing uninterruptible-by-assignment work. Insertion is
#: deliberately excluded from cancellation: once text delivery has begun, cancelling
#: would leave a partially inserted transcript with no way to know how much landed.
BUSY_STATES = frozenset(
    {SessionState.RECORDING, SessionState.TRANSCRIBING, SessionState.INSERTING}
)


class InvalidTransition(Exception):
    """Raised when a trigger is not legal for the current state.

    Callers surface this to the user; they never swallow it and never force the
    state field directly.
    """

    def __init__(self, state: SessionState, trigger: Trigger) -> None:
        super().__init__(f"cannot apply {trigger.value!r} while {state.value!r}")
        self.state = state
        self.trigger = trigger


@dataclass
class SessionMachine:
    state: SessionState = SessionState.IDLE
    #: Monotonic id so late events from a superseded session can be discarded.
    session_id: int = 0
    history: list[SessionState] = field(default_factory=list)

    def can(self, trigger: Trigger) -> bool:
        return (self.state, trigger) in _TRANSITIONS

    def apply(self, trigger: Trigger) -> SessionState:
        """Advance the machine, or raise InvalidTransition."""
        try:
            nxt = _TRANSITIONS[(self.state, trigger)]
        except KeyError:
            raise InvalidTransition(self.state, trigger) from None
        self.history.append(self.state)
        self.state = nxt
        if trigger is Trigger.START:
            self.session_id += 1
        return nxt

    @property
    def is_busy(self) -> bool:
        return self.state in BUSY_STATES

    @property
    def is_terminal(self) -> bool:
        return self.state in TERMINAL_STATES
