"""Slice 3: persisted settings.

Local JSON under the user's profile. Atomic writes, and a damaged file falls back
to defaults instead of preventing startup.
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .shortcuts import ShortcutMap, default_shortcuts

log = logging.getLogger(__name__)

APP_DIR_NAME = "VoiceDictation"


def default_data_dir() -> Path:
    """Per-user application data directory.

    Windows uses %APPDATA%; other platforms get an XDG-style path so the tests
    and any future port have somewhere sensible to write.
    """
    appdata = os.environ.get("APPDATA")
    if appdata:
        return Path(appdata) / APP_DIR_NAME
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg else Path.home() / ".config"
    return base / APP_DIR_NAME


@dataclass
class Settings:
    #: None means "the Windows default input device".
    microphone_index: int | None = None
    microphone_name: str = ""
    model: str = "tiny.en"
    language: str = "en"
    launch_at_login: bool = False
    overlay_x: int | None = None
    overlay_y: int | None = None
    overlay_enabled: bool = True
    #: When False, the previous clipboard contents are left replaced.
    restore_clipboard: bool = True
    #: When False, text is inserted even if the foreground window changed.
    #: Off by default: silent insertion into the wrong app is the worse failure.
    require_focus_match: bool = True
    #: When False, no transcript is retained after delivery.
    keep_last_transcript: bool = True
    theme: str = "system"
    shortcuts: dict[str, str] = field(default_factory=lambda: default_shortcuts().as_dict())

    def shortcut_map(self) -> ShortcutMap:
        return ShortcutMap.from_dict(self.shortcuts)

    def with_shortcuts(self, shortcuts: ShortcutMap) -> Settings:
        self.shortcuts = shortcuts.as_dict()
        return self

    def to_json(self) -> str:
        return json.dumps({"version": 1, **asdict(self)}, indent=2, ensure_ascii=False)

    @classmethod
    def from_dict(cls, data: dict) -> Settings:
        """Build from stored data, ignoring unknown keys and wrong types.

        Every field falls back to its default individually, so one bad value
        cannot discard the user's other settings.
        """
        defaults = cls()
        if not isinstance(data, dict):
            return defaults
        values = {}
        for name, default in asdict(defaults).items():
            if name not in data:
                values[name] = default
                continue
            raw = data[name]
            if default is None or isinstance(raw, type(default)) or (
                isinstance(default, int) and isinstance(raw, int)
            ):
                values[name] = raw
            else:
                log.warning("ignoring invalid value for %r in settings", name)
                values[name] = default
        return cls(**values)


class SettingsStore:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    def load(self) -> Settings:
        if not self.path.exists():
            return Settings()
        try:
            return Settings.from_dict(json.loads(self.path.read_text(encoding="utf-8")))
        except (json.JSONDecodeError, OSError, UnicodeDecodeError, TypeError) as exc:
            log.error("could not read %s (%s); using defaults", self.path, exc)
            return Settings()

    def save(self, settings: Settings) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix(".tmp")
        temp.write_text(settings.to_json(), encoding="utf-8")
        temp.replace(self.path)


@dataclass
class Paths:
    """Every file the application writes. Documented for the privacy section."""

    data_dir: Path

    @classmethod
    def default(cls) -> Paths:
        return cls(default_data_dir())

    @property
    def settings(self) -> Path:
        return self.data_dir / "settings.json"

    @property
    def vocabulary(self) -> Path:
        return self.data_dir / "vocabulary.json"

    @property
    def log_file(self) -> Path:
        return self.data_dir / "dictation.log"
