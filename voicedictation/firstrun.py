"""Slice 3: first-run readiness checks.

Each check returns an actionable message. The probes are injected, so the
decision logic is testable without a microphone, a model, or Windows.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class CheckStatus(str, Enum):
    OK = "ok"
    WARNING = "warning"
    FAILED = "failed"


@dataclass(frozen=True)
class CheckResult:
    name: str
    status: CheckStatus
    message: str
    #: What the user should do. Empty when nothing is needed.
    remedy: str = ""

    @property
    def blocking(self) -> bool:
        return self.status is CheckStatus.FAILED


def check_microphone(list_devices) -> CheckResult:
    try:
        devices = list(list_devices())
    except Exception as exc:
        return CheckResult(
            "Microphone",
            CheckStatus.FAILED,
            f"Could not query audio devices: {exc}",
            "Check that your audio drivers are installed and try again.",
        )
    if not devices:
        return CheckResult(
            "Microphone",
            CheckStatus.FAILED,
            "No microphone was found.",
            "Connect a microphone, then allow desktop apps to use it under "
            "Settings > Privacy & security > Microphone.",
        )
    return CheckResult(
        "Microphone", CheckStatus.OK, f"{len(devices)} input device(s) available."
    )


def check_hotkey(register, shortcut: str) -> CheckResult:
    try:
        register(shortcut)
    except Exception as exc:
        return CheckResult(
            "Shortcut",
            CheckStatus.FAILED,
            f"Could not register {shortcut}: {exc}",
            "Another application may already own this shortcut. Choose a "
            "different one in Settings.",
        )
    return CheckResult("Shortcut", CheckStatus.OK, f"{shortcut} is available.")


def check_model(is_available, model: str) -> CheckResult:
    try:
        available = bool(is_available(model))
    except Exception as exc:
        return CheckResult(
            "Speech model",
            CheckStatus.WARNING,
            f"Could not verify the {model} model: {exc}",
            "It will be downloaded on first use, which needs a one-time "
            "internet connection.",
        )
    if not available:
        return CheckResult(
            "Speech model",
            CheckStatus.WARNING,
            f"The {model} model is not downloaded yet.",
            "It downloads automatically the first time you dictate. This is the "
            "only time the app uses the network; speech never leaves your machine.",
        )
    return CheckResult("Speech model", CheckStatus.OK, f"{model} is ready.")


def check_insertion(has_focus_support) -> CheckResult:
    if not has_focus_support():
        return CheckResult(
            "Text insertion",
            CheckStatus.WARNING,
            "Focus verification is unavailable, so text can only be copied to "
            "the clipboard.",
            "Install pywin32 to enable direct insertion.",
        )
    return CheckResult("Text insertion", CheckStatus.OK, "Direct insertion is available.")


@dataclass
class FirstRunReport:
    results: list[CheckResult]

    @property
    def ready(self) -> bool:
        """Warnings do not block: a degraded mode is still usable."""
        return not any(r.blocking for r in self.results)

    @property
    def blocking(self) -> list[CheckResult]:
        return [r for r in self.results if r.blocking]

    def summary(self) -> str:
        if self.ready:
            warnings = sum(1 for r in self.results if r.status is CheckStatus.WARNING)
            if warnings:
                return f"Ready, with {warnings} thing(s) to be aware of."
            return "Everything is ready."
        first = self.blocking[0]
        return f"{first.name}: {first.message}"


def run_checks(
    *, list_devices, register_hotkey, model_available, focus_support, model: str, shortcut: str
) -> FirstRunReport:
    return FirstRunReport(
        [
            check_microphone(list_devices),
            check_hotkey(register_hotkey, shortcut),
            check_model(model_available, model),
            check_insertion(focus_support),
        ]
    )
