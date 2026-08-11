import sys
from types import SimpleNamespace

from voicedictation.app import Application
from voicedictation.shortcuts import default_shortcuts


def test_push_to_talk_hooks_require_the_full_shortcut(monkeypatch):
    registrations = []

    def add_hotkey(combo, callback, **kwargs):
        registrations.append((combo, callback, kwargs))

    keyboard = SimpleNamespace(add_hotkey=add_hotkey)
    monkeypatch.setitem(sys.modules, "keyboard", keyboard)

    app = Application.__new__(Application)
    app.settings = SimpleNamespace(shortcut_map=default_shortcuts)
    app.engine = SimpleNamespace(toggle=lambda: None, cancel=lambda: None)
    app.copy_last = lambda: None
    app.reinsert_last = lambda: None
    app._call = lambda callback: callback()
    push_states = []
    app._push_to_talk = push_states.append

    app._register_shortcuts()

    push_hooks = [entry for entry in registrations if entry[0] == "ctrl+alt+space"]
    assert len(push_hooks) == 2
    assert push_hooks[0][2] == {}
    assert push_hooks[1][2] == {"trigger_on_release": True}

    push_hooks[0][1]()
    push_hooks[1][1]()
    assert push_states == [True, False]
