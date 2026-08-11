"""Application wiring: adapters, engine, shortcuts, tray, and overlay.

This is the only module that knows about every concern at once. It is also the
least testable part of the app by nature, so it is kept to assembly and
marshalling -- every decision it needs has already been made in a tested module.
"""

from __future__ import annotations

import logging
import queue
import sys

from .adapters.audio import PyAudioCapture
from .adapters.transcriber import WhisperTranscriber
from .adapters.windows import WindowsClipboard, WindowsFocusTracker, WindowsInjector
from .autostart import AutoStart
from .engine import SessionEngine
from .events import Delivered, Failed, Level, Rejected, StateChanged, Transcript
from .insertion import TextDelivery
from .session import SessionState
from .settings import Paths, Settings, SettingsStore
from .shortcuts import Action, ShortcutError
from .vocabulary import VocabularyStore

log = logging.getLogger(__name__)

UI_TICK_MS = 50


class Application:
    def __init__(self, paths: Paths | None = None) -> None:
        self.paths = paths or Paths.default()
        self.settings_store = SettingsStore(self.paths.settings)
        self.settings: Settings = self.settings_store.load()
        self.vocabulary_store = VocabularyStore(self.paths.vocabulary)
        self.vocabulary = self.vocabulary_store.load()

        self.audio = PyAudioCapture(device_index=self.settings.microphone_index)
        self.delivery = TextDelivery(
            WindowsFocusTracker(),
            WindowsClipboard(),
            WindowsInjector(),
            restore_clipboard=self.settings.restore_clipboard,
            require_focus_match=self.settings.require_focus_match,
        )
        self.engine = SessionEngine(
            self.audio,
            WhisperTranscriber(
                model_name=self.settings.model, language=self.settings.language
            ),
            self.delivery,
            self.vocabulary,
        )
        self.autostart = AutoStart()

        self.root = None
        self.overlay = None
        self.tray = None
        self._calls: queue.Queue = queue.Queue()  # tray thread -> UI thread
        self._running = True

    # -- lifecycle -------------------------------------------------------------

    def run(self) -> int:
        import tkinter as tk

        self.engine.start()
        self.root = tk.Tk()
        self.root.withdraw()  # tray-first: no main window

        self._register_shortcuts()
        self._start_tray()
        self._build_surface()
        self.autostart.apply(self.settings.launch_at_login)

        self.root.after(UI_TICK_MS, self._tick)
        try:
            self.root.mainloop()
        finally:
            self.quit()
        return 0

    def quit(self) -> None:
        if not self._running:
            return
        self._running = False
        try:
            import keyboard

            keyboard.unhook_all_hotkeys()
        except Exception:
            pass
        if self.tray is not None:
            self.tray.stop()
        if not self.engine.shutdown():
            log.warning("the session worker did not stop cleanly")
        self.audio.close()
        try:
            if self.root is not None:
                self.root.quit()
        except Exception:
            pass

    # -- shortcuts -------------------------------------------------------------

    def _register_shortcuts(self) -> None:
        import keyboard

        shortcuts = self.settings.shortcut_map()
        handlers = {
            Action.TOGGLE_DICTATION: self.engine.toggle,
            Action.CANCEL: self.engine.cancel,
            Action.COPY_LAST: lambda: self._call(self.copy_last),
            Action.REINSERT_LAST: lambda: self._call(self.reinsert_last),
        }
        for action, handler in handlers.items():
            binding = shortcuts.get(action)
            if binding is None:
                continue
            try:
                keyboard.add_hotkey(binding.canonical.replace("win", "windows"), handler)
            except (ValueError, ShortcutError, Exception) as exc:
                log.error("could not register %s for %s: %s", binding, action.value, exc)

        push = shortcuts.get(Action.PUSH_TO_TALK)
        if push is not None:
            # Hands-free is the toggle binding; push-to-talk records only while
            # the keys are held, which is why it needs press/release hooks.
            combo = push.canonical.replace("win", "windows")
            try:
                keyboard.add_hotkey(
                    combo, lambda: self._push_to_talk(True)
                )
                keyboard.add_hotkey(
                    combo,
                    lambda: self._push_to_talk(False),
                    trigger_on_release=True,
                )
            except Exception as exc:
                log.error("could not register push-to-talk %s: %s", combo, exc)

    def _push_to_talk(self, pressed: bool) -> None:
        from .events import Command

        self.engine.submit(Command.START if pressed else Command.STOP)

    # -- tray ------------------------------------------------------------------

    def _actions(self) -> dict:
        return {
            "toggle": lambda *_: self.engine.toggle(),
            "cancel": lambda *_: self.engine.cancel(),
            "copy_last": lambda *_: self._call(self.copy_last),
            "reinsert_last": lambda *_: self._call(self.reinsert_last),
            "undo_last": lambda *_: self._call(self.delivery.undo_last),
            "show_overlay": lambda *_: self._call(self.show_overlay),
            "open_vocabulary": lambda *_: self._call(self.open_vocabulary),
            "open_settings": lambda *_: self._call(self.open_settings),
            "quit": lambda *_: self._call(self.quit),
        }

    def _start_tray(self) -> None:
        from . import tray as tray_module

        if not tray_module.available():
            log.warning("pystray/Pillow are not installed; using the status window")
            return
        self.tray = tray_module.TrayIcon(self._actions())
        self.tray.run_detached()

    def _build_surface(self) -> None:
        """The overlay is the primary surface; without a tray icon the user
        needs a real window, because otherwise there would be no way to reach
        settings or quit."""
        if self.tray is not None:
            from .overlay import Overlay

            self.overlay = Overlay(
                self.root,
                self.settings,
                on_move=self._remember_position,
                on_copy_history=self.copy_history,
            )
            self.overlay.set_state(SessionState.IDLE)
        else:
            from .ui import StatusWindow

            self.overlay = StatusWindow(self.root, self.settings, self._actions())

    def _call(self, fn) -> None:
        """Marshal a tray/hotkey-thread callback onto the UI thread."""
        self._calls.put(fn)

    # -- user actions ----------------------------------------------------------

    def copy_last(self) -> None:
        if self.delivery.copy_last() is None:
            self._notify("There is no transcript to copy yet.")

    def copy_history(self, text: str) -> None:
        try:
            self.delivery.copy_text(text)
        except Exception as exc:
            self._notify(f"Could not copy transcript: {exc}")

    def reinsert_last(self) -> None:
        try:
            self.delivery.reinsert_last()
        except Exception as exc:
            self._notify(str(exc))

    def show_overlay(self) -> None:
        if self.overlay is None:
            return
        restore = getattr(self.overlay, "restore", self.overlay.show)
        restore()

    def open_vocabulary(self) -> None:
        from .manager import VocabularyWindow

        VocabularyWindow(self.root, self.vocabulary, self._save_vocabulary)

    def open_settings(self) -> None:
        from .manager import SettingsWindow

        SettingsWindow(
            self.root, self.settings, self._save_settings, microphones=self._microphones()
        )

    def _microphones(self) -> list[tuple[int, str]]:
        try:
            import pyaudio

            audio = pyaudio.PyAudio()
            devices = []
            for index in range(audio.get_device_count()):
                info = audio.get_device_info_by_index(index)
                if info.get("maxInputChannels", 0) > 0:
                    devices.append((index, str(info.get("name", f"Device {index}"))))
            audio.terminate()
            return devices
        except Exception as exc:
            log.warning("could not list microphones: %s", exc)
            return []

    def _save_vocabulary(self, vocabulary) -> None:
        # The engine holds this same object, so edits apply to the next
        # dictation with no restart.
        self.vocabulary_store.save(vocabulary)

    def _save_settings(self, settings: Settings) -> None:
        self.settings_store.save(settings)
        self.autostart.apply(settings.launch_at_login)
        self.delivery._restore_clipboard = settings.restore_clipboard
        self.delivery._require_focus_match = settings.require_focus_match
        self._notify("Settings saved. Shortcut changes apply after a restart.")

    def _remember_position(self, x: int, y: int) -> None:
        self.settings.overlay_x = x
        self.settings.overlay_y = y
        self.settings_store.save(self.settings)

    def _notify(self, message: str) -> None:
        if self.tray is not None:
            self.tray.notify(message)
        else:
            log.info("%s", message)

    # -- UI tick ---------------------------------------------------------------

    def _tick(self) -> None:
        if not self._running:
            return
        while True:
            try:
                self._calls.get_nowait()()
            except queue.Empty:
                break
            except Exception as exc:
                log.error("action failed: %s", exc)

        for event in self.engine.drain_events():
            self._handle(event)

        if self.overlay is not None:
            self.overlay.refresh()
        if self.root is not None:
            self.root.after(UI_TICK_MS, self._tick)

    def _handle(self, event) -> None:
        if isinstance(event, StateChanged):
            self._set_state(event.state)
        elif isinstance(event, Level):
            if self.overlay is not None:
                self.overlay.set_level(event.rms)
        elif isinstance(event, Transcript):
            if not self.settings.keep_last_transcript:
                self.delivery.last = None
            else:
                adder = getattr(self.overlay, "add_transcript", None)
                if adder is not None:
                    adder(event.text)
            setter = getattr(self.overlay, "set_transcript", None)
            if setter is not None:
                setter(event.text)
        elif isinstance(event, Delivered):
            if self.overlay is not None:
                self.overlay.set_state(SessionState.COMPLETE)
        elif isinstance(event, Failed):
            self._report_failure(event)
        elif isinstance(event, Rejected):
            if self.overlay is not None:
                self.overlay.set_state(self.overlay._state, event.reason)

    def _set_state(self, state: SessionState) -> None:
        if self.overlay is not None:
            self.overlay.set_state(state)
        if self.tray is not None:
            self.tray.set_state(state)

    def _report_failure(self, event: Failed) -> None:
        message = event.message
        if event.text:
            message += " Your words were kept - use 'copy last transcript'."
        if self.overlay is not None:
            self.overlay.set_state(SessionState.ERROR, message[:60])
        self._notify(message)


def main(argv: list[str] | None = None) -> int:
    paths = Paths.default()
    paths.data_dir.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        handlers=[logging.StreamHandler(), logging.FileHandler(paths.log_file, encoding="utf-8")],
    )
    try:
        return Application(paths).run()
    except Exception:
        log.exception("fatal error")
        return 1


if __name__ == "__main__":
    sys.exit(main())
