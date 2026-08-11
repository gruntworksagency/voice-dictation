import sys
from types import SimpleNamespace

from voicedictation.adapters import windows


def test_paste_waits_before_clipboard_can_be_restored(monkeypatch):
    actions = []
    keyboard = SimpleNamespace(send=lambda keys: actions.append(("send", keys)))
    monkeypatch.setitem(sys.modules, "keyboard", keyboard)
    monkeypatch.setattr(
        windows.time, "sleep", lambda seconds: actions.append(("sleep", seconds))
    )

    injector = windows.WindowsInjector()
    injector.paste()

    assert actions == [
        ("sleep", injector.paste_settle_seconds),
        ("send", "ctrl+v"),
        ("sleep", injector.paste_restore_settle_seconds),
    ]
