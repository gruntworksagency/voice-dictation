"""The asynchronous session engine.

One worker thread owns the state machine, the microphone, and the model. The UI
thread only submits commands and drains events, so no blocking audio shutdown or
model inference can ever stall it.

Because there is exactly one worker consuming one command queue, two inferences
can never overlap and a hotkey press can never be silently dropped -- it is
either acted on or answered with a Rejected event.
"""

from __future__ import annotations

import logging
import queue
import threading

from .events import (
    Command,
    Delivered,
    Failed,
    Level,
    Rejected,
    StateChanged,
    Transcript,
)
from .presentation import rms_of
from .ports import AudioCapture, TextOutput, Transcriber
from .session import InvalidTransition, SessionMachine, SessionState, Trigger
from .vocabulary import NullTextProcessor

log = logging.getLogger(__name__)

#: How long a recording turn waits on an empty command queue before reading the
#: next audio chunk. Small enough that stop/cancel feels immediate.
_POLL_INTERVAL = 0.01

#: Level events drive the overlay meter. One per N chunks (~4/sec at 16 kHz)
#: is enough to look live without flooding the event queue.
_LEVEL_EVERY_N_CHUNKS = 4


class SessionEngine:
    def __init__(
        self,
        audio: AudioCapture,
        transcriber: Transcriber,
        output: TextOutput,
        processor=None,
        *,
        shutdown_timeout: float = 5.0,
    ) -> None:
        self._audio = audio
        self._transcriber = transcriber
        self._output = output
        # Slice 4: dictionary/snippet processing. Held by reference, so edits
        # made in the UI apply to the next dictation without a restart.
        self._processor = processor if processor is not None else NullTextProcessor()
        self._shutdown_timeout = shutdown_timeout

        self._commands: queue.Queue[Command] = queue.Queue()
        self._events: queue.Queue[object] = queue.Queue()
        self._machine = SessionMachine()
        self._thread: threading.Thread | None = None
        self._stopped = threading.Event()
        self._last_transcript: str | None = None

    # -- public API (UI thread) ------------------------------------------------

    def start(self) -> None:
        if self._thread is not None:
            return  # idempotent
        self._thread = threading.Thread(
            target=self._run, name="dictation-session", daemon=True
        )
        self._thread.start()

    def submit(self, command: Command) -> None:
        """Queue an intent. Never blocks, never drops."""
        self._commands.put(command)

    def toggle(self) -> None:
        self.submit(Command.TOGGLE)

    def cancel(self) -> None:
        self.submit(Command.CANCEL)

    def drain_events(self) -> list[object]:
        """Return every event emitted since the last call. Call from the UI thread."""
        out: list[object] = []
        while True:
            try:
                out.append(self._events.get_nowait())
            except queue.Empty:
                return out

    @property
    def last_transcript(self) -> str | None:
        return self._last_transcript

    def shutdown(self) -> bool:
        """Stop the worker within a bounded time. Idempotent.

        Returns True if the worker exited cleanly, False if it had to be
        abandoned after the timeout (reported, never hidden).
        """
        self._stopped.set()
        self.submit(Command.SHUTDOWN)
        thread = self._thread
        if thread is None:
            return True
        thread.join(timeout=self._shutdown_timeout)
        if thread.is_alive():
            log.warning("session worker did not exit within %ss", self._shutdown_timeout)
            return False
        self._thread = None
        return True

    # -- worker thread ---------------------------------------------------------

    def _emit(self, event: object) -> None:
        self._events.put(event)

    def _apply(self, trigger: Trigger) -> bool:
        """Advance the machine and announce the new state.

        Returns False (and emits Rejected) instead of raising, so one bad input
        can never kill the worker.
        """
        try:
            state = self._machine.apply(trigger)
        except InvalidTransition as exc:
            self._emit(Rejected(trigger, self._machine.state, str(exc)))
            return False
        self._emit(StateChanged(state, self._machine.session_id))
        return True

    def _settle(self) -> None:
        """Return a terminal state to idle so the next hotkey starts clean."""
        if self._machine.is_terminal:
            self._apply(Trigger.RESET)

    def _run(self) -> None:
        while not self._stopped.is_set():
            command = self._commands.get()
            if command is Command.SHUTDOWN:
                break
            self._handle_idle_command(command)
        self._drain_pending()

    def _handle_idle_command(self, command: Command) -> None:
        if command in (Command.TOGGLE, Command.START):
            if self._apply(Trigger.START):
                self._run_turn()
                self._settle()
        else:
            # STOP/CANCEL with nothing running: answer the keypress rather than
            # ignore it.
            trigger = Trigger.STOP if command is Command.STOP else Trigger.CANCEL
            self._emit(
                Rejected(trigger, self._machine.state, "no dictation session is active")
            )

    def _run_turn(self) -> None:
        """Drive one dictation session from RECORDING to a terminal state."""
        pcm = self._record()
        if pcm is None:
            return
        text = self._transcribe(pcm)
        if text is None:
            return
        self._deliver(text)

    def _record(self) -> bytes | None:
        """Capture audio until stopped or cancelled. Returns None if the session
        ended without usable audio."""
        cancelled = False
        chunks = 0
        # Capture the insertion target now, while the user's application still
        # has focus -- before any overlay or window of ours can steal it.
        try:
            self._output.prepare()
        except Exception as exc:
            log.warning("output.prepare failed: %s", exc)

        try:
            self._audio.start()
        except Exception as exc:  # device failure
            self._fail(f"microphone unavailable: {exc}")
            self._safe_stop_audio()
            return None

        try:
            while True:
                # Capture first, then check for input. Polling first would let a
                # fast stop discard the leading audio of a short utterance.
                # read_chunk() blocks briefly, which is what paces this loop.
                chunk = self._audio.read_chunk()
                if chunk is None:  # stream ended on its own
                    break
                chunks += 1
                if chunks % _LEVEL_EVERY_N_CHUNKS == 0:
                    self._emit(Level(rms_of(chunk), self._machine.session_id))
                command = self._poll_command()
                if command in (Command.STOP, Command.TOGGLE):
                    break
                if command is Command.CANCEL:
                    cancelled = True
                    break
                if command is Command.SHUTDOWN:
                    # Flag it so the outer loop also exits.
                    self._stopped.set()
                    cancelled = True
                    break
                if command is Command.START:
                    self._emit(
                        Rejected(
                            Trigger.START,
                            self._machine.state,
                            "already recording",
                        )
                    )
        except Exception as exc:
            self._fail(f"recording failed: {exc}")
            self._safe_stop_audio()
            return None

        pcm = self._safe_stop_audio()

        if cancelled:
            self._apply(Trigger.CANCEL)
            return None
        if not self._apply(Trigger.STOP):
            return None
        if not pcm:
            self._fail("no audio was captured")
            return None
        return pcm

    def _transcribe(self, pcm: bytes) -> str | None:
        # A cancel that arrived while the model was loading/starting is honoured
        # before we commit to a potentially long inference.
        if self._consume_cancel():
            self._apply(Trigger.CANCEL)
            return None
        try:
            # The personal dictionary biases the model before it runs; exact
            # replacements are then applied to its output (documented precedence).
            text = self._transcriber.transcribe(
                pcm, prompt=self._processor.prompt()
            ).strip()
        except Exception as exc:
            self._fail(f"transcription failed: {exc}")
            return None
        if not text:
            self._fail("no speech detected")
            return None

        try:
            processed = self._processor.process(text)
        except Exception as exc:
            # A bad rule must never cost the user their words: keep the raw text.
            log.warning("vocabulary processing failed: %s", exc)
            processed = NullTextProcessor().process(text)

        text = processed.text
        self._last_transcript = text
        self._emit(
            Transcript(
                text,
                self._machine.session_id,
                raw=processed.original,
                applied=processed.applied,
            )
        )
        if self._consume_cancel():
            self._apply(Trigger.CANCEL)
            return None
        if not self._apply(Trigger.TRANSCRIBED):
            return None
        return text

    def _deliver(self, text: str) -> None:
        try:
            self._output.deliver(text)
        except Exception as exc:
            # The transcript is already emitted and retained, so the user can
            # still copy or reinsert it.
            self._fail(f"could not insert text: {exc}", text=text)
            return
        self._apply(Trigger.INSERTED)
        self._emit(Delivered(text, self._machine.session_id))

    # -- helpers ---------------------------------------------------------------

    def _poll_command(self) -> Command | None:
        """Non-blocking: the audio read is what paces the recording loop."""
        try:
            return self._commands.get_nowait()
        except queue.Empty:
            return None

    def _consume_cancel(self) -> bool:
        """Drain queued commands, reporting whether a cancel is pending.

        Commands other than CANCEL/SHUTDOWN that arrive mid-inference are
        rejected with feedback rather than queued into the next session, so a
        stray hotkey cannot start a second turn behind this one.
        """
        cancelled = False
        while True:
            try:
                command = self._commands.get_nowait()
            except queue.Empty:
                return cancelled
            if command is Command.CANCEL:
                cancelled = True
            elif command is Command.SHUTDOWN:
                self._stopped.set()
                cancelled = True
            else:
                self._emit(
                    Rejected(
                        Trigger.START,
                        self._machine.state,
                        "busy with the current dictation",
                    )
                )

    def _safe_stop_audio(self) -> bytes:
        """Release the device exactly once per turn; safe after a failed start."""
        try:
            return self._audio.stop() or b""
        except Exception as exc:
            log.warning("audio stop failed: %s", exc)
            return b""

    def _fail(self, message: str, *, text: str | None = None) -> None:
        # Failures are also surfaced through the UI, but the durable log is
        # essential for diagnosing Windows-only adapter and device failures.
        # Never log `text`: it may contain the user's dictated content.
        log.error("session failed: %s", message)
        self._apply(Trigger.FAIL)
        self._emit(Failed(message, self._machine.session_id, text))

    def _drain_pending(self) -> None:
        """Final cleanup on worker exit: never leave the device open."""
        if self._machine.state is SessionState.RECORDING:
            self._safe_stop_audio()
            self._apply(Trigger.CANCEL)
        self._settle()
