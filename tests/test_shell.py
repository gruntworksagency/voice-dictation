"""Slice 3: shortcuts, settings, autostart, overlay presentation, first-run."""

from __future__ import annotations

import json

import pytest

from voicedictation.autostart import AutoStart, launch_command
from voicedictation.firstrun import CheckStatus, run_checks
from voicedictation.presentation import (
    build_overlay,
    format_elapsed,
    level_bars,
    rms_of,
)
from voicedictation.session import SessionState
from voicedictation.settings import Settings, SettingsStore
from voicedictation.shortcuts import (
    Action,
    ShortcutError,
    ShortcutMap,
    default_shortcuts,
    parse_shortcut,
)

# -- shortcuts --------------------------------------------------------------


@pytest.mark.parametrize(
    "text,expected",
    [
        ("ctrl+shift+d", "ctrl+shift+d"),
        ("Shift+Ctrl+D", "ctrl+shift+d"),  # order is canonicalised
        ("CTRL + ALT + X", "ctrl+alt+x"),
        ("control+space", "ctrl+space"),
        ("win+h", "win+h"),
        ("super+h", "win+h"),  # alias
        ("ctrl+win", "ctrl+win"),  # modifier-only, as the prototype shipped
    ],
)
def test_shortcuts_are_canonicalised(text, expected):
    assert parse_shortcut(text).canonical == expected


def test_reordering_modifiers_is_the_same_binding():
    assert parse_shortcut("shift+ctrl+a") == parse_shortcut("ctrl+shift+a")


@pytest.mark.parametrize("text", ["", "   ", "+", "ctrl", "shift"])
def test_unusable_shortcuts_are_rejected(text):
    with pytest.raises(ShortcutError):
        parse_shortcut(text)


def test_two_non_modifier_keys_are_rejected():
    with pytest.raises(ShortcutError, match="more than one non-modifier key"):
        parse_shortcut("ctrl+a+b")


@pytest.mark.parametrize("text", ["ctrl+alt+delete", "alt+f4", "win+l"])
def test_reserved_windows_shortcuts_are_rejected(text):
    with pytest.raises(ShortcutError, match="reserved"):
        parse_shortcut(text)


def test_conflicts_are_detected_before_saving():
    shortcuts = ShortcutMap({Action.CANCEL: "ctrl+alt+x"})
    with pytest.raises(ShortcutError, match="already assigned to"):
        shortcuts.bind(Action.COPY_LAST, "ctrl+alt+x")


def test_conflict_detection_ignores_modifier_order():
    shortcuts = ShortcutMap({Action.CANCEL: "ctrl+shift+q"})
    with pytest.raises(ShortcutError):
        shortcuts.bind(Action.COPY_LAST, "shift+ctrl+q")


def test_rebinding_the_same_action_is_not_a_conflict():
    shortcuts = ShortcutMap({Action.CANCEL: "ctrl+alt+x"})
    shortcuts.bind(Action.CANCEL, "ctrl+alt+z")
    assert shortcuts.get(Action.CANCEL).canonical == "ctrl+alt+z"


def test_defaults_have_no_internal_conflicts():
    shortcuts = default_shortcuts()
    canonical = list(shortcuts.as_dict().values())
    assert len(canonical) == len(set(canonical))
    assert len(canonical) == len(Action)


def test_bad_stored_bindings_are_skipped_not_fatal():
    shortcuts = ShortcutMap.from_dict(
        {"cancel": "ctrl+alt+x", "copy_last": "!!!", "not_an_action": "ctrl+b"}
    )
    assert shortcuts.get(Action.CANCEL) is not None
    assert shortcuts.get(Action.COPY_LAST) is None


# -- settings ---------------------------------------------------------------


def test_settings_round_trip(tmp_path):
    store = SettingsStore(tmp_path / "settings.json")
    settings = Settings(model="base.en", launch_at_login=True, overlay_x=100, overlay_y=200)
    store.save(settings)

    loaded = store.load()
    assert loaded.model == "base.en"
    assert loaded.launch_at_login is True
    assert loaded.overlay_x == 100


def test_missing_settings_file_gives_defaults(tmp_path):
    assert SettingsStore(tmp_path / "absent.json").load().model == "tiny.en"


def test_corrupt_settings_file_does_not_block_startup(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text("not json at all", encoding="utf-8")
    assert SettingsStore(path).load().model == "tiny.en"


def test_one_bad_value_does_not_discard_the_others(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"model": "small.en", "overlay_enabled": "yes please"}), encoding="utf-8")

    loaded = SettingsStore(path).load()
    assert loaded.model == "small.en"
    assert loaded.overlay_enabled is True  # fell back to the default


def test_unknown_keys_from_a_newer_version_are_ignored(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"model": "base.en", "future_option": 42}), encoding="utf-8")
    assert SettingsStore(path).load().model == "base.en"


def test_focus_protection_is_on_by_default():
    """Silent insertion into the wrong app is the worse failure, so this
    defaults to safe."""
    assert Settings().require_focus_match is True


def test_settings_carry_shortcuts():
    settings = Settings()
    shortcuts = settings.shortcut_map()
    assert shortcuts.get(Action.TOGGLE_DICTATION).canonical == "ctrl+win"


def test_settings_save_is_atomic(tmp_path):
    store = SettingsStore(tmp_path / "settings.json")
    store.save(Settings())
    assert list(tmp_path.glob("*.tmp")) == []


# -- autostart --------------------------------------------------------------


class FakeRegistry:
    def __init__(self):
        self.values: dict[str, str] = {}
        self.writes = 0

    def read(self, name):
        return self.values.get(name)

    def write(self, name, command):
        self.values[name] = command
        self.writes += 1

    def delete(self, name):
        self.values.pop(name, None)


def test_autostart_enable_and_disable_cleanly():
    registry = FakeRegistry()
    autostart = AutoStart(registry)

    assert autostart.enabled is False
    assert autostart.enable("cmd") is True
    assert autostart.enabled is True
    assert autostart.disable() is True
    assert autostart.enabled is False
    assert registry.values == {}, "disabling must leave no dangling entry"


def test_enabling_twice_writes_once():
    registry = FakeRegistry()
    autostart = AutoStart(registry)
    autostart.enable("cmd")
    autostart.enable("cmd")
    assert registry.writes == 1


def test_enabling_rewrites_a_moved_install_path():
    registry = FakeRegistry()
    autostart = AutoStart(registry)
    autostart.enable("old-path")
    autostart.enable("new-path")
    assert registry.values["VoiceDictation"] == "new-path"


def test_disabling_when_absent_succeeds():
    assert AutoStart(FakeRegistry()).disable() is True


def test_apply_follows_the_setting():
    registry = FakeRegistry()
    autostart = AutoStart(registry)
    autostart.apply(True)
    assert autostart.enabled is True
    autostart.apply(False)
    assert autostart.enabled is False


def test_launch_command_quotes_paths_with_spaces():
    command = launch_command(r"C:\Program Files\Python\python.exe", r"C:\My Apps\dictation.py")
    assert command == '"C:\\Program Files\\Python\\python.exe" "C:\\My Apps\\dictation.py"'


# -- overlay presentation ---------------------------------------------------


@pytest.mark.parametrize(
    "seconds,expected",
    [(0, "0:00"), (5, "0:05"), (65, "1:05"), (600, "10:00"), (-3, "0:00")],
)
def test_elapsed_formatting(seconds, expected):
    assert format_elapsed(seconds) == expected


def test_level_meter_is_empty_at_silence_and_full_at_peak():
    assert level_bars(0.0) == 0
    assert level_bars(1.0) == 12


def test_level_meter_responds_to_normal_speech():
    """A linear meter would sit near-empty here and tell the user nothing."""
    quiet = level_bars(0.01)
    normal = level_bars(0.1)
    assert 0 < quiet < normal < 12


def test_rms_of_silence_and_tone():
    assert rms_of(b"\x00" * 100) == 0.0
    assert rms_of(b"") == 0.0
    loud = (32000).to_bytes(2, "little", signed=True) * 50
    assert rms_of(loud) == pytest.approx(0.976, abs=0.01)


@pytest.mark.parametrize("state", list(SessionState))
def test_every_state_has_an_overlay_representation(state):
    model = build_overlay(state)
    assert model.label
    assert model.color.startswith("#")
    assert model.accessible_text


def test_overlay_shows_the_timer_and_meter_only_while_recording():
    recording = build_overlay(SessionState.RECORDING, elapsed=12, level=0.3)
    assert recording.elapsed == "0:12"
    assert recording.bars > 0

    processing = build_overlay(SessionState.TRANSCRIBING, elapsed=12, level=0.3)
    assert processing.elapsed is None
    assert processing.bars == 0


def test_overlay_names_the_microphone_and_mode():
    model = build_overlay(SessionState.RECORDING, microphone="Blue Yeti", mode="Push to talk")
    assert "Blue Yeti" in model.accessible_text
    assert "Push to talk" in model.accessible_text


def test_accessible_text_does_not_rely_on_colour():
    model = build_overlay(SessionState.ERROR, detail="microphone unavailable")
    assert "Problem" in model.accessible_text
    assert "microphone unavailable" in model.accessible_text


def test_dark_and_light_themes_differ():
    light = build_overlay(SessionState.IDLE, theme="light")
    dark = build_overlay(SessionState.IDLE, theme="dark")
    assert light.background != dark.background


def test_unknown_theme_falls_back_to_light():
    assert build_overlay(SessionState.IDLE, theme="nonsense").background == (
        build_overlay(SessionState.IDLE, theme="light").background
    )


# -- first run --------------------------------------------------------------


def ok_checks(**overrides):
    kwargs = dict(
        list_devices=lambda: ["mic"],
        register_hotkey=lambda s: None,
        model_available=lambda m: True,
        focus_support=lambda: True,
        model="tiny.en",
        shortcut="ctrl+win",
    )
    kwargs.update(overrides)
    return run_checks(**kwargs)


def test_a_healthy_system_is_ready():
    report = ok_checks()
    assert report.ready is True
    assert report.summary() == "Everything is ready."


def test_no_microphone_blocks_with_an_actionable_remedy():
    report = ok_checks(list_devices=lambda: [])
    assert report.ready is False
    assert "Privacy" in report.blocking[0].remedy


def test_an_audio_subsystem_error_blocks():
    def explode():
        raise OSError("no audio service")

    report = ok_checks(list_devices=explode)
    assert report.ready is False


def test_a_taken_shortcut_blocks_and_points_at_settings():
    def register(shortcut):
        raise ValueError("already in use")

    report = ok_checks(register_hotkey=register)
    assert report.ready is False
    assert "Settings" in report.blocking[0].remedy


def test_a_missing_model_warns_but_does_not_block():
    report = ok_checks(model_available=lambda m: False)
    assert report.ready is True
    statuses = [r.status for r in report.results]
    assert CheckStatus.WARNING in statuses
    assert "1 thing(s)" in report.summary()


def test_missing_focus_support_degrades_to_clipboard_only():
    report = ok_checks(focus_support=lambda: False)
    assert report.ready is True
    insertion = [r for r in report.results if r.name == "Text insertion"][0]
    assert insertion.status is CheckStatus.WARNING
    assert "clipboard" in insertion.message


@pytest.mark.parametrize("text", ["a", "space", "f1", "!!!"])
def test_a_bare_key_is_rejected_as_a_global_hotkey(text):
    """It would fire whenever the user typed that key in any application."""
    with pytest.raises(ShortcutError, match="at least one modifier"):
        parse_shortcut(text)
