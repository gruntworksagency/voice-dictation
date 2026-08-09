"""Every valid and invalid transition of the session state machine."""

from __future__ import annotations

import itertools

import pytest

from voicedictation.session import (
    InvalidTransition,
    SessionMachine,
    SessionState,
    Trigger,
)

VALID = [
    (SessionState.IDLE, Trigger.START, SessionState.RECORDING),
    (SessionState.RECORDING, Trigger.STOP, SessionState.TRANSCRIBING),
    (SessionState.RECORDING, Trigger.CANCEL, SessionState.CANCELLED),
    (SessionState.RECORDING, Trigger.FAIL, SessionState.ERROR),
    (SessionState.TRANSCRIBING, Trigger.TRANSCRIBED, SessionState.INSERTING),
    (SessionState.TRANSCRIBING, Trigger.CANCEL, SessionState.CANCELLED),
    (SessionState.TRANSCRIBING, Trigger.FAIL, SessionState.ERROR),
    (SessionState.INSERTING, Trigger.INSERTED, SessionState.COMPLETE),
    (SessionState.INSERTING, Trigger.FAIL, SessionState.ERROR),
    (SessionState.COMPLETE, Trigger.RESET, SessionState.IDLE),
    (SessionState.CANCELLED, Trigger.RESET, SessionState.IDLE),
    (SessionState.ERROR, Trigger.RESET, SessionState.IDLE),
]

VALID_PAIRS = {(s, t) for s, t, _ in VALID}


@pytest.mark.parametrize("state,trigger,expected", VALID)
def test_valid_transitions(state, trigger, expected):
    machine = SessionMachine(state=state)
    assert machine.apply(trigger) is expected
    assert machine.state is expected


@pytest.mark.parametrize(
    "state,trigger",
    [
        pair
        for pair in itertools.product(SessionState, Trigger)
        if pair not in VALID_PAIRS
    ],
)
def test_invalid_transitions_are_rejected(state, trigger):
    machine = SessionMachine(state=state)
    assert not machine.can(trigger)
    with pytest.raises(InvalidTransition):
        machine.apply(trigger)
    assert machine.state is state, "a rejected trigger must not mutate state"


def test_session_id_increments_only_on_start():
    machine = SessionMachine()
    assert machine.session_id == 0
    machine.apply(Trigger.START)
    assert machine.session_id == 1
    machine.apply(Trigger.STOP)
    machine.apply(Trigger.TRANSCRIBED)
    assert machine.session_id == 1


def test_full_happy_path_returns_to_idle():
    machine = SessionMachine()
    for trigger in (
        Trigger.START,
        Trigger.STOP,
        Trigger.TRANSCRIBED,
        Trigger.INSERTED,
        Trigger.RESET,
    ):
        machine.apply(trigger)
    assert machine.state is SessionState.IDLE


def test_insertion_cannot_be_cancelled():
    """Cancelling mid-insertion would leave a partial transcript with no way to
    know how much landed, so the transition does not exist."""
    machine = SessionMachine(state=SessionState.INSERTING)
    assert not machine.can(Trigger.CANCEL)


def test_busy_and_terminal_classification():
    assert SessionMachine(state=SessionState.RECORDING).is_busy
    assert SessionMachine(state=SessionState.TRANSCRIBING).is_busy
    assert not SessionMachine(state=SessionState.IDLE).is_busy
    assert SessionMachine(state=SessionState.ERROR).is_terminal
    assert not SessionMachine(state=SessionState.RECORDING).is_terminal
