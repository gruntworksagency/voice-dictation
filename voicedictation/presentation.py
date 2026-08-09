"""Slice 3: what the overlay shows, decided without any UI toolkit.

Keeping this separate means the labels, colours, timer formatting, level meter,
and accessibility text are all testable, and the tray/overlay widgets stay dumb.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from .session import SessionState

#: Palette per appearance mode. "system" is resolved by the widget layer.
_COLORS = {
    "light": {
        "idle": "#3c3c3c",
        "recording": "#c62828",
        "busy": "#ef6c00",
        "success": "#2e7d32",
        "error": "#c62828",
        "background": "#f5f5f5",
    },
    "dark": {
        "idle": "#d0d0d0",
        "recording": "#ff6b6b",
        "busy": "#ffb74d",
        "success": "#81c784",
        "error": "#ff6b6b",
        "background": "#1e1e1e",
    },
}

_ROLE = {
    SessionState.IDLE: "idle",
    SessionState.RECORDING: "recording",
    SessionState.TRANSCRIBING: "busy",
    SessionState.INSERTING: "busy",
    SessionState.COMPLETE: "success",
    SessionState.CANCELLED: "idle",
    SessionState.ERROR: "error",
}

_LABEL = {
    SessionState.IDLE: "Ready",
    SessionState.RECORDING: "Listening",
    SessionState.TRANSCRIBING: "Processing",
    SessionState.INSERTING: "Inserting",
    SessionState.COMPLETE: "Inserted",
    SessionState.CANCELLED: "Cancelled",
    SessionState.ERROR: "Problem",
}


def format_elapsed(seconds: float) -> str:
    """M:SS, clamped at zero so a clock adjustment cannot render "-0:01"."""
    total = max(0, int(seconds))
    return f"{total // 60}:{total % 60:02d}"


def level_bars(rms: float, bars: int = 12) -> int:
    """Map a 0.0-1.0 input level onto meter segments.

    Logarithmic, because a linear meter sits nearly empty for normal speech and
    gives the user no feedback that the microphone is actually working.
    """
    if rms <= 0:
        return 0
    db = 20 * math.log10(min(rms, 1.0))
    fraction = max(0.0, min(1.0, (db + 60.0) / 60.0))  # -60 dBFS .. 0 dBFS
    return max(1, round(fraction * bars))


def rms_of(pcm: bytes) -> float:
    """Normalised RMS of signed 16-bit little-endian PCM, without numpy."""
    if len(pcm) < 2:
        return 0.0
    count = len(pcm) // 2
    total = 0
    for index in range(0, count * 2, 2):
        sample = int.from_bytes(pcm[index : index + 2], "little", signed=True)
        total += sample * sample
    return math.sqrt(total / count) / 32768.0


@dataclass(frozen=True)
class OverlayModel:
    """Everything the overlay draws, already decided."""

    label: str
    color: str
    background: str
    elapsed: str | None
    bars: int
    microphone: str
    mode: str
    detail: str
    #: Screen-reader text. Conveys state without relying on colour.
    accessible_text: str


def build_overlay(
    state: SessionState,
    *,
    elapsed: float | None = None,
    level: float = 0.0,
    microphone: str = "Default microphone",
    mode: str = "Toggle",
    detail: str = "",
    theme: str = "light",
) -> OverlayModel:
    palette = _COLORS.get(theme if theme in _COLORS else "light")
    role = _ROLE[state]
    label = _LABEL[state]

    recording = state is SessionState.RECORDING
    elapsed_text = format_elapsed(elapsed) if recording and elapsed is not None else None
    bars = level_bars(level) if recording else 0

    parts = [label]
    if elapsed_text:
        parts.append(elapsed_text)
    if detail:
        parts.append(detail)
    parts.append(f"microphone {microphone}")
    parts.append(f"{mode} mode")

    return OverlayModel(
        label=label,
        color=palette[role],
        background=palette["background"],
        elapsed=elapsed_text,
        bars=bars,
        microphone=microphone,
        mode=mode,
        detail=detail,
        accessible_text=", ".join(parts),
    )
