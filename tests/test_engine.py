"""Engine behaviour: threading, cancellation, failure recovery, and shutdown.

Every test drives the real worker thread through fake ports, so these cover the
concurrency contract -- not just the transition table.
"""

from __future__ import annotations

import threading
import time

import pytest

from voicedictation.engine import SessionEngine
from voicedictation.events import Command, Delivered, Failed, Rejected, StateChanged
from voicedictation.session import SessionState

from .fakes import FakeAudio, FakeOutput, FakeTranscriber

TIMEOUT = 5.0


class Harness:
    """Starts an engine and accumulates its events for assertion."""

    def __init__(self, audio=None, transcriber=None, output=None):
        self.audio = audio or FakeAudio()
        self.transcriber = transcriber or FakeTranscriber()
        self.output = output or FakeOutput()
        self.engine = SessionEngine(self.audio, self.transcriber, self.output)
        self.events: list[object] = []
        self.engine.start()

    def poll(self) -> None:
        self.events.extend(self.engine.drain_events())

    def wait_for(self, predicate, timeout: float = TIMEOUT):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.poll()
            match = predicate(self.events)
            if match:
                return match
            time.sleep(0.005)
        self.poll()
        raise AssertionError(f"timed out; events were: {self.events}")

    def wait_for_state(self, state: SessionState):
        return self.wait_for(
            lambda evs: any(
                isinstance(e, StateChanged) and e.state is state for e in evs
            )
        )

    def wait_for_type(self, cls):
        def find(evs):
            return next((e for e in evs if isinstance(e, cls)), None)

        return self.wait_for(find)

    def states(self) -> list[SessionState]:
        self.poll()
        return [e.state for e in self.events if isinstance(e, StateChanged)]

    def close(self) -> bool:
        return self.engine.shutdown()


@pytest.fixture
def harness():
    made: list[Harness] = []

    def make(**kwargs):
        h = Harness(**kwargs)
        made.append(h)
        return h

    yield make
    for h in made:
        h.close()


def test_happy_path_delivers_text_and_returns_to_idle(harness):
    h = harness()
    h.engine.toggle()
    h.wait_for_state(SessionState.RECORDING)
    h.engine.toggle()

    delivered = h.wait_for_type(Delivered)
    assert delivered.text == "hello world"
    assert h.output.delivered == ["hello world"]

    h.wait_for(
        lambda evs: [e.state for e in evs if isinstance(e, StateChanged)][-1]
        is SessionState.IDLE
    )
    assert h.states()[:5] == [
        SessionState.RECORDING,
        SessionState.TRANSCRIBING,
        SessionState.INSERTING,
        SessionState.COMPLETE,
        SessionState.IDLE,
    ]
    assert h.audio.stopped == 1, "the device must be released exactly once per turn"
    assert not h.audio.open


def test_cancel_during_recording_skips_transcription(harness):
    h = harness()
    h.engine.toggle()
    h.wait_for_state(SessionState.RECORDING)
    h.engine.cancel()

    h.wait_for_state(SessionState.CANCELLED)
    h.wait_for_state(SessionState.IDLE)
    assert h.transcriber.calls == 0
    assert h.output.delivered == []
    assert not h.audio.open


def test_cancel_during_transcription_is_honoured(harness):
    gate = threading.Event()
    transcriber = FakeTranscriber()
    transcriber.gate = gate
    h = harness(transcriber=transcriber)

    h.engine.toggle()
    h.wait_for_state(SessionState.RECORDING)
    h.engine.toggle()
    h.wait_for_state(SessionState.TRANSCRIBING)

    h.engine.cancel()
    gate.set()  # let the (already running) inference finish

    h.wait_for_state(SessionState.CANCELLED)
    assert h.output.delivered == [], "a cancelled session must not insert text"


def test_microphone_failure_reports_error_and_recovers(harness):
    h = harness(audio=FakeAudio(fail_on_start=OSError("no input device")))
    h.engine.toggle()

    failure = h.wait_for_type(Failed)
    assert "microphone unavailable" in failure.message
    h.wait_for_state(SessionState.IDLE)
    assert h.audio.stopped == 1, "cleanup must run even when start() raised"

    # The engine is still usable afterwards.
    h.engine.toggle()
    h.wait_for(lambda evs: sum(isinstance(e, Failed) for e in evs) == 2)


def test_transcription_failure_reports_error_and_recovers(harness, caplog):
    caplog.set_level("ERROR", logger="voicedictation.engine")
    h = harness(transcriber=FakeTranscriber(error=RuntimeError("model exploded")))
    h.engine.toggle()
    h.wait_for_state(SessionState.RECORDING)
    h.engine.toggle()

    failure = h.wait_for_type(Failed)
    assert "transcription failed" in failure.message
    assert "session failed: transcription failed: model exploded" in caplog.text
    h.wait_for_state(SessionState.IDLE)
    assert h.output.delivered == []


def test_insertion_failure_preserves_the_transcript(harness):
    h = harness(output=FakeOutput(error=RuntimeError("focus lost")))
    h.engine.toggle()
    h.wait_for_state(SessionState.RECORDING)
    h.engine.toggle()

    failure = h.wait_for_type(Failed)
    assert "could not insert text" in failure.message
    assert failure.text == "hello world", "the user's speech must be recoverable"
    assert h.engine.last_transcript == "hello world"


def test_silence_is_reported_rather_than_inserted(harness):
    h = harness(transcriber=FakeTranscriber(text="   "))
    h.engine.toggle()
    h.wait_for_state(SessionState.RECORDING)
    h.engine.toggle()

    failure = h.wait_for_type(Failed)
    assert "no speech detected" in failure.message
    assert h.output.delivered == []


def test_rapid_hotkeys_never_overlap_inference(harness):
    h = harness()
    for _ in range(8):
        h.engine.toggle()

    h.wait_for_type(Delivered)
    time.sleep(0.2)
    assert h.close(), "worker must still shut down cleanly after hotkey spam"
    assert h.transcriber.max_concurrent == 1, "two inferences ran at once"
    assert h.audio.started == h.audio.stopped, "every start must be paired with a stop"


def test_input_while_busy_is_answered_not_dropped(harness):
    gate = threading.Event()
    transcriber = FakeTranscriber()
    transcriber.gate = gate
    h = harness(transcriber=transcriber)

    h.engine.toggle()
    h.wait_for_state(SessionState.RECORDING)
    h.engine.toggle()
    h.wait_for_state(SessionState.TRANSCRIBING)

    h.engine.submit(Command.START)
    gate.set()

    rejected = h.wait_for_type(Rejected)
    assert "busy" in rejected.reason


def test_stop_without_a_session_is_rejected(harness):
    h = harness()
    h.engine.submit(Command.STOP)

    rejected = h.wait_for_type(Rejected)
    assert rejected.state is SessionState.IDLE
    assert "no dictation session" in rejected.reason
    assert h.audio.started == 0


def test_start_while_recording_is_rejected(harness):
    h = harness()
    h.engine.toggle()
    h.wait_for_state(SessionState.RECORDING)
    h.engine.submit(Command.START)

    rejected = h.wait_for_type(Rejected)
    assert "already recording" in rejected.reason
    assert h.audio.started == 1


def test_shutdown_during_recording_is_bounded_and_releases_the_device(harness):
    h = harness()
    h.engine.toggle()
    h.wait_for_state(SessionState.RECORDING)

    started = time.monotonic()
    assert h.close() is True
    assert time.monotonic() - started < TIMEOUT
    assert not h.audio.open, "shutdown must not orphan the audio stream"
    assert h.audio.stopped >= 1


def test_shutdown_is_idempotent_and_safe_before_start():
    engine = SessionEngine(FakeAudio(), FakeTranscriber(), FakeOutput())
    assert engine.shutdown() is True  # never started
    engine.start()
    assert engine.shutdown() is True
    assert engine.shutdown() is True


def test_engine_start_is_idempotent(harness):
    h = harness()
    h.engine.start()
    h.engine.start()
    h.engine.toggle()
    h.wait_for_state(SessionState.RECORDING)
    h.engine.toggle()
    h.wait_for_type(Delivered)
    assert h.transcriber.calls == 1, "a second worker would duplicate the session"


def test_stream_ending_on_its_own_finishes_the_turn(harness):
    audio = FakeAudio()
    audio.max_chunks = 3
    h = harness(audio=audio)
    h.engine.toggle()

    delivered = h.wait_for_type(Delivered)
    assert delivered.text == "hello world"
    assert audio.stopped == 1


# -- Slice 2 + 4 integration through the engine -----------------------------


def test_insertion_target_is_captured_before_recording_starts(harness):
    """prepare() must run while the user's app still has focus."""
    h = harness()
    h.engine.toggle()
    h.wait_for_state(SessionState.RECORDING)
    assert h.output.prepared == 1

    h.engine.toggle()
    h.wait_for_type(Delivered)
    assert h.output.prepared == 1, "prepare must fire once per session"


def test_vocabulary_is_applied_to_the_transcript(harness):
    from voicedictation.vocabulary import Entry, EntryKind, Vocabulary

    vocab = Vocabulary([Entry(EntryKind.REPLACEMENT, "hello world", "Hello, World!")])
    h = Harness()
    h.engine = SessionEngine(h.audio, h.transcriber, h.output, vocab)
    h.engine.start()
    h.engine.toggle()
    h.wait_for_state(SessionState.RECORDING)
    h.engine.toggle()

    delivered = h.wait_for_type(Delivered)
    assert delivered.text == "Hello, World!"
    h.engine.shutdown()


def test_the_raw_transcript_is_kept_for_reversal(harness):
    from voicedictation.events import Transcript
    from voicedictation.vocabulary import Entry, EntryKind, Vocabulary

    vocab = Vocabulary([Entry(EntryKind.REPLACEMENT, "hello world", "Hi")])
    h = Harness()
    h.engine = SessionEngine(h.audio, h.transcriber, h.output, vocab)
    h.engine.start()
    h.engine.toggle()
    h.wait_for_state(SessionState.RECORDING)
    h.engine.toggle()

    transcript = h.wait_for_type(Transcript)
    assert transcript.text == "Hi"
    assert transcript.raw == "hello world", "the user must be able to revert"
    assert transcript.applied[0].replacement == "Hi"
    h.engine.shutdown()


def test_dictionary_terms_are_offered_to_the_model(harness):
    from voicedictation.vocabulary import Entry, EntryKind, Vocabulary

    vocab = Vocabulary([Entry(EntryKind.TERM, "Kubernetes")])
    h = Harness()
    h.engine = SessionEngine(h.audio, h.transcriber, h.output, vocab)
    h.engine.start()
    h.engine.toggle()
    h.wait_for_state(SessionState.RECORDING)
    h.engine.toggle()
    h.wait_for_type(Delivered)

    assert h.transcriber.last_prompt == "Kubernetes"
    h.engine.shutdown()


def test_a_broken_vocabulary_never_costs_the_user_their_words(harness):
    class ExplodingProcessor:
        def prompt(self):
            return None

        def process(self, text):
            raise RuntimeError("bad rule")

    h = Harness()
    h.engine = SessionEngine(h.audio, h.transcriber, h.output, ExplodingProcessor())
    h.engine.start()
    h.engine.toggle()
    h.wait_for_state(SessionState.RECORDING)
    h.engine.toggle()

    delivered = h.wait_for_type(Delivered)
    assert delivered.text == "hello world", "raw text must survive a bad rule"
    h.engine.shutdown()


def test_level_events_are_emitted_while_recording(harness):
    from voicedictation.events import Level

    h = harness()
    h.engine.toggle()
    h.wait_for_type(Level)
    h.engine.cancel()


def test_a_failing_prepare_does_not_break_the_session(harness):
    class BadPrepare(FakeOutput):
        def prepare(self):
            raise RuntimeError("no window manager")

    h = harness(output=BadPrepare())
    h.engine.toggle()
    h.wait_for_state(SessionState.RECORDING)
    h.engine.toggle()
    h.wait_for_type(Delivered)
