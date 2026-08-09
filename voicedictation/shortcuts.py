"""Slice 3: shortcut parsing, normalisation, and conflict detection.

Platform-free so the validation rules can be tested and so a bad binding is
rejected *before* it reaches the OS hotkey API, where failures are opaque.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class Action(str, Enum):
    """Every rebindable action."""

    PUSH_TO_TALK = "push_to_talk"
    TOGGLE_DICTATION = "toggle_dictation"
    CANCEL = "cancel"
    COPY_LAST = "copy_last"
    REINSERT_LAST = "reinsert_last"


#: Modifier spellings accepted from users and config files, mapped to canonical form.
_MODIFIER_ALIASES = {
    "ctrl": "ctrl",
    "control": "ctrl",
    "alt": "alt",
    "option": "alt",
    "shift": "shift",
    "win": "win",
    "windows": "win",
    "super": "win",
    "cmd": "win",
    "meta": "win",
}

#: Canonical modifier order, so ctrl+shift+a and shift+ctrl+a are one binding.
_MODIFIER_ORDER = ("ctrl", "alt", "shift", "win")

#: Bindings the OS owns or that would trap the user. Rejected outright.
_RESERVED = {
    "ctrl+alt+delete",
    "ctrl+shift+escape",
    "win+l",
    "alt+tab",
    "alt+f4",
    "win+d",
}


class ShortcutError(ValueError):
    """An invalid or unusable shortcut. Message is user-facing."""


@dataclass(frozen=True)
class Shortcut:
    modifiers: tuple[str, ...]
    key: str

    def __str__(self) -> str:
        return "+".join((*self.modifiers, self.key))

    @property
    def canonical(self) -> str:
        return str(self)


def parse_shortcut(text: str) -> Shortcut:
    """Parse "Ctrl+Shift+D" into a canonical Shortcut, or raise ShortcutError."""
    if not text or not text.strip():
        raise ShortcutError("a shortcut cannot be empty")

    parts = [p.strip().lower() for p in text.replace(" ", "").split("+") if p.strip()]
    if not parts:
        raise ShortcutError(f"{text!r} is not a valid shortcut")

    modifiers: list[str] = []
    keys: list[str] = []
    for part in parts:
        canonical = _MODIFIER_ALIASES.get(part)
        if canonical is not None:
            if canonical not in modifiers:
                modifiers.append(canonical)
        else:
            keys.append(part)

    if len(keys) > 1:
        raise ShortcutError(
            f"{text!r} has more than one non-modifier key ({', '.join(keys)})"
        )

    if not keys:
        # Modifier-only bindings are allowed (the prototype shipped ctrl+win),
        # but a single bare modifier would fire constantly.
        if len(modifiers) < 2:
            raise ShortcutError(
                f"{text!r} needs a key, or at least two modifiers held together"
            )
        key = modifiers.pop()
    else:
        key = keys[0]
        if not modifiers:
            # A bare key as a *global* hotkey would fire whenever the user types
            # it in any application.
            raise ShortcutError(
                f"{text!r} needs at least one modifier (Ctrl, Alt, Shift, or Win)"
            )

    ordered = tuple(m for m in _MODIFIER_ORDER if m in modifiers)
    shortcut = Shortcut(ordered, key)

    if shortcut.canonical in _RESERVED:
        raise ShortcutError(f"{shortcut} is reserved by Windows and cannot be used")
    return shortcut


@dataclass(frozen=True)
class ShortcutConflict:
    action: Action
    other: Action
    shortcut: str


class ShortcutMap:
    """The set of bound actions. Rejects a conflicting binding before saving."""

    def __init__(self, bindings: dict[Action, str] | None = None) -> None:
        self._bindings: dict[Action, Shortcut] = {}
        for action, text in (bindings or {}).items():
            self.bind(action, text)

    def bind(self, action: Action, text: str) -> Shortcut:
        """Bind, raising ShortcutError if another action already owns it."""
        shortcut = parse_shortcut(text)
        conflict = self.conflict_for(action, shortcut)
        if conflict is not None:
            raise ShortcutError(
                f"{shortcut} is already assigned to "
                f"{conflict.other.value.replace('_', ' ')}"
            )
        self._bindings[action] = shortcut
        return shortcut

    def conflict_for(self, action: Action, shortcut: Shortcut) -> ShortcutConflict | None:
        for other, bound in self._bindings.items():
            if other is not action and bound.canonical == shortcut.canonical:
                return ShortcutConflict(action, other, shortcut.canonical)
        return None

    def get(self, action: Action) -> Shortcut | None:
        return self._bindings.get(action)

    def unbind(self, action: Action) -> bool:
        return self._bindings.pop(action, None) is not None

    def as_dict(self) -> dict[str, str]:
        return {a.value: s.canonical for a, s in self._bindings.items()}

    @classmethod
    def from_dict(cls, data: dict) -> ShortcutMap:
        """Load bindings, skipping unknown or invalid ones rather than failing.

        A settings file written by a newer version must not stop the app from
        starting; defaults fill the gaps.
        """
        shortcuts = cls()
        for key, value in (data or {}).items():
            try:
                action = Action(str(key))
            except ValueError:
                continue
            try:
                shortcuts.bind(action, str(value))
            except ShortcutError:
                continue
        return shortcuts


DEFAULT_SHORTCUTS: dict[Action, str] = {
    Action.TOGGLE_DICTATION: "ctrl+win",
    Action.PUSH_TO_TALK: "ctrl+alt+space",
    Action.CANCEL: "ctrl+alt+x",
    Action.COPY_LAST: "ctrl+alt+c",
    Action.REINSERT_LAST: "ctrl+alt+v",
}


def default_shortcuts() -> ShortcutMap:
    return ShortcutMap(dict(DEFAULT_SHORTCUTS))
