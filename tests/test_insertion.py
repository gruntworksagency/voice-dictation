"""Slice 2: focus verification, clipboard handling, and fallback ordering."""

from __future__ import annotations

import pytest

from voicedictation.insertion import (
    FocusChanged,
    InsertionFailed,
    InsertionMethod,
    TextDelivery,
)

UNICODE = "Café — naïve 日本語 «quotes» 🎤"
MULTILINE = "line one\nline two\n\n  indented third"


class FakeFocus:
    def __init__(self, target="editor"):
        self.target = target
        self.capture_calls = 0

    def capture(self):
        self.capture_calls += 1
        return self.target

    def current(self):
        return self.target

    def restore(self, target):
        self.target = target
        return True


class FakeClipboard:
    def __init__(self, initial=None, fail_get=False, fail_set=False):
        self.value = initial
        self.fail_get = fail_get
        self.fail_set = fail_set
        self.writes: list[str] = []

    def get(self):
        if self.fail_get:
            raise RuntimeError("clipboard locked")
        return self.value

    def set(self, text):
        if self.fail_set:
            raise RuntimeError("clipboard locked")
        self.value = text
        self.writes.append(text)


class FakeInjector:
    def __init__(self, paste_error=None, type_error=None):
        self.paste_error = paste_error
        self.type_error = type_error
        self.pasted = 0
        self.typed: list[str] = []
        self.undos = 0

    def paste(self):
        if self.paste_error:
            raise self.paste_error
        self.pasted += 1

    def type_text(self, text):
        if self.type_error:
            raise self.type_error
        self.typed.append(text)

    def undo(self):
        self.undos += 1


def build(focus=None, clipboard=None, injector=None, **kwargs):
    focus = focus or FakeFocus()
    clipboard = clipboard if clipboard is not None else FakeClipboard("previous")
    injector = injector or FakeInjector()
    delivery = TextDelivery(focus, clipboard, injector, **kwargs)
    delivery.prepare()
    return delivery, focus, clipboard, injector


def test_paste_is_the_primary_path():
    delivery, _, clipboard, injector = build()
    delivery.deliver("hello")

    assert injector.pasted == 1
    assert injector.typed == [], "typing must not be used when paste works"
    assert delivery.last_result.method is InsertionMethod.PASTE
    assert clipboard.writes[0] == "hello"


@pytest.mark.parametrize("text", [UNICODE, MULTILINE, "tab\tseparated", "a" * 5000])
def test_text_is_delivered_verbatim(text):
    """The clipboard carries the text as one string, so nothing is transformed."""
    delivery, _, clipboard, injector = build()
    delivery.deliver(text)

    assert clipboard.writes[0] == text
    assert injector.pasted == 1


def test_previous_clipboard_is_restored():
    delivery, _, clipboard, _ = build(clipboard=FakeClipboard("user's earlier copy"))
    delivery.deliver("dictated")

    assert clipboard.value == "user's earlier copy"
    assert delivery.last_result.clipboard_restored is True


def test_clipboard_is_not_restored_when_disabled():
    delivery, _, clipboard, _ = build(
        clipboard=FakeClipboard("earlier"), restore_clipboard=False
    )
    delivery.deliver("dictated")

    assert clipboard.value == "dictated"
    assert delivery.last_result.clipboard_restored is False


def test_empty_previous_clipboard_is_left_alone():
    delivery, _, clipboard, _ = build(clipboard=FakeClipboard(None))
    delivery.deliver("dictated")

    assert clipboard.value == "dictated"
    assert delivery.last_result.clipboard_restored is False


def test_focus_change_refuses_to_type_and_keeps_the_text():
    focus = FakeFocus("editor")
    delivery, _, clipboard, injector = build(focus=focus)
    focus.target = "some other app"  # the user clicked away mid-dictation

    with pytest.raises(FocusChanged):
        delivery.deliver("secret words")

    assert injector.pasted == 0
    assert injector.typed == []
    assert clipboard.value == "secret words", "the transcript must stay recoverable"


def test_unknown_target_is_treated_as_unsafe():
    """If the target could not be captured, we do not guess."""

    class BlindFocus(FakeFocus):
        def capture(self):
            return None

    delivery, _, _, injector = build(focus=BlindFocus())
    with pytest.raises(FocusChanged):
        delivery.deliver("text")
    assert injector.pasted == 0


def test_focus_enforcement_can_be_switched_off():
    focus = FakeFocus("editor")
    delivery, _, _, injector = build(focus=focus, require_focus_match=False)
    focus.target = "another app"

    delivery.deliver("text")
    assert injector.pasted == 1


def test_typing_is_the_fallback_when_paste_fails():
    delivery, _, _, injector = build(
        injector=FakeInjector(paste_error=RuntimeError("no paste"))
    )
    delivery.deliver("fallback text")

    assert injector.typed == ["fallback text"]
    assert delivery.last_result.method is InsertionMethod.TYPED
    assert any("paste failed" in note for note in delivery.last_result.notes)


def test_total_failure_leaves_the_transcript_on_the_clipboard():
    """The user's words are the thing that must survive."""
    delivery, _, clipboard, _ = build(
        injector=FakeInjector(
            paste_error=RuntimeError("no paste"), type_error=RuntimeError("no typing")
        )
    )
    with pytest.raises(InsertionFailed):
        delivery.deliver("precious words")

    assert clipboard.value == "precious words"
    assert delivery.last_result.method is InsertionMethod.CLIPBOARD_ONLY


def test_unusable_clipboard_falls_back_to_typing():
    delivery, _, _, injector = build(clipboard=FakeClipboard(fail_set=True))
    delivery.deliver("typed instead")

    assert injector.typed == ["typed instead"]
    assert delivery.last_result.method is InsertionMethod.TYPED


def test_unreadable_clipboard_still_inserts():
    delivery, _, _, injector = build(clipboard=FakeClipboard("x", fail_get=True))
    delivery.deliver("text")

    assert injector.pasted == 1
    assert delivery.last_result.clipboard_restored is False


def test_target_is_captured_at_recording_start_not_delivery():
    """prepare() runs before any of our UI can steal focus."""
    focus = FakeFocus("editor")
    delivery = TextDelivery(focus, FakeClipboard(), FakeInjector())
    assert focus.capture_calls == 0
    delivery.prepare()
    assert focus.capture_calls == 1


def test_copy_last_puts_the_transcript_back():
    delivery, _, clipboard, _ = build()
    delivery.deliver("remembered")
    clipboard.set("something else")

    assert delivery.copy_last() == "remembered"
    assert clipboard.value == "remembered"


def test_copy_last_without_a_transcript_is_harmless():
    delivery, _, _, _ = build()
    assert delivery.copy_last() is None


def test_copy_text_copies_an_explicit_history_item_in_full():
    delivery, _, clipboard, _ = build()
    text = "older transcript\nwith its full second line"

    assert delivery.copy_text(text) == text
    assert clipboard.value == text


def test_reinsert_targets_the_current_window_by_consent():
    focus = FakeFocus("editor")
    delivery, _, _, injector = build(focus=focus)
    delivery.deliver("text")
    focus.target = "a different app"

    result = delivery.reinsert_last()  # the user explicitly asked
    assert result.method is InsertionMethod.PASTE
    assert injector.pasted == 2


def test_reinsert_without_a_transcript_fails_clearly():
    delivery, _, _, _ = build()
    with pytest.raises(InsertionFailed):
        delivery.reinsert_last()


def test_undo_uses_the_applications_own_undo():
    delivery, _, _, injector = build()
    delivery.deliver("oops")

    assert delivery.undo_last() is True
    assert injector.undos == 1
    assert delivery.undo_last() is False, "undo must not repeat"


def test_undo_refuses_after_focus_moved():
    focus = FakeFocus("editor")
    delivery, _, _, injector = build(focus=focus)
    delivery.deliver("text")
    focus.target = "another app"

    assert delivery.undo_last() is False
    assert injector.undos == 0, "undo must never fire into the wrong application"
