"""Slice 3: launch at login.

Uses the per-user Run key, which needs no administrator rights -- consistent
with TASK-315's rule that administrator-only operation is out of scope.

The Windows registry calls are isolated in ``_RegistryBackend``; the enable/
disable/state logic above it is backend-agnostic and tested with a fake.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

log = logging.getLogger(__name__)

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "VoiceDictation"


class _RegistryBackend:
    """The real Windows backend. NOT executed during development on Linux."""

    def read(self, name: str) -> str | None:
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
                value, _ = winreg.QueryValueEx(key, name)
                return str(value)
        except FileNotFoundError:
            return None
        except OSError as exc:
            log.warning("could not read the Run key: %s", exc)
            return None

    def write(self, name: str, command: str) -> None:
        import winreg

        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, command)

    def delete(self, name: str) -> None:
        import winreg

        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE
            ) as key:
                winreg.DeleteValue(key, name)
        except FileNotFoundError:
            pass  # already absent: disabling is idempotent


def launch_command(executable: str | None = None, script: str | None = None) -> str:
    """The command written to the Run key.

    Quoted so paths with spaces (``C:\\Program Files\\...``) survive, which is
    the usual cause of a launch-at-login entry that silently does nothing.
    """
    exe = executable if executable is not None else sys.executable
    if script is None and getattr(sys, "frozen", False):
        # A packaged build is its own entry point.
        return f'"{exe}"'
    target = script if script is not None else str(Path(__file__).resolve().parent.parent / "dictation.py")
    return f'"{exe}" "{target}"'


class AutoStart:
    def __init__(self, backend=None, *, name: str = VALUE_NAME) -> None:
        self._backend = backend if backend is not None else _RegistryBackend()
        self._name = name

    @property
    def enabled(self) -> bool:
        return self._backend.read(self._name) is not None

    def enable(self, command: str | None = None) -> bool:
        """Idempotent. Rewrites the command if the install path moved."""
        target = command if command is not None else launch_command()
        try:
            if self._backend.read(self._name) == target:
                return True
            self._backend.write(self._name, target)
            return True
        except OSError as exc:
            log.error("could not enable launch at login: %s", exc)
            return False

    def disable(self) -> bool:
        """Idempotent: succeeds when the entry is already absent."""
        try:
            self._backend.delete(self._name)
            return True
        except OSError as exc:
            log.error("could not disable launch at login: %s", exc)
            return False

    def apply(self, enabled: bool) -> bool:
        return self.enable() if enabled else self.disable()
