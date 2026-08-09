"""Slice 4: local personal dictionary, replacement rules, and voice snippets.

Everything here is on-device and platform-free. No network access exists in this
module by construction: it imports only the standard library.

Precedence, applied in this fixed order and documented for the user:

1. **Snippets** -- a voice trigger expands to saved text, preserving its exact
   casing, punctuation, whitespace, and line breaks.
2. **Replacement rules** -- deterministic ``heard text -> desired text``.
3. **Phonetic aliases** -- dictionary terms the model tends to mishear.

Within each category the longest trigger wins, so "new york city" beats
"new york".

Text produced by a rule is *frozen*: no later rule, in any category, can rewrite
it. Every rule therefore sees only the model's own output. Two consequences the
user can rely on:

- A saved snippet is inserted exactly as saved, even if a replacement rule
  matches words inside its body.
- The result never depends on the order entries were added in, so it is
  deterministic and reproducible.
"""

from __future__ import annotations

import csv
import io
import json
import logging
import re
import unicodedata
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

log = logging.getLogger(__name__)


class EntryKind(str, Enum):
    SNIPPET = "snippet"
    REPLACEMENT = "replacement"
    ALIAS = "alias"
    #: A term with no replacement: it only biases the model's prompt.
    TERM = "term"


#: The order categories are applied in. Also the conflict-precedence order.
CATEGORY_ORDER = (EntryKind.SNIPPET, EntryKind.REPLACEMENT, EntryKind.ALIAS)


class VocabularyError(ValueError):
    """Invalid entry or import data. Always carries a user-facing message."""


@dataclass(frozen=True)
class Entry:
    kind: EntryKind
    #: What the user says (matched case-insensitively).
    trigger: str
    #: What it becomes. Saved formatting is preserved verbatim on expansion.
    replacement: str = ""
    enabled: bool = True
    notes: str = ""

    def __post_init__(self) -> None:
        if not self.trigger or not self.trigger.strip():
            raise VocabularyError("a trigger cannot be empty")
        if self.kind is not EntryKind.TERM and not self.replacement:
            raise VocabularyError(
                f"{self.kind.value} {self.trigger!r} needs a replacement"
            )

    @property
    def key(self) -> str:
        return normalise(self.trigger)

    def to_dict(self) -> dict:
        return {
            "kind": self.kind.value,
            "trigger": self.trigger,
            "replacement": self.replacement,
            "enabled": self.enabled,
            "notes": self.notes,
        }

    @classmethod
    def from_dict(cls, data: dict) -> Entry:
        try:
            kind = EntryKind(str(data["kind"]).strip().lower())
        except (KeyError, ValueError):
            raise VocabularyError(f"unknown or missing entry kind: {data!r}") from None
        trigger = str(data.get("trigger", "")).strip()
        enabled = data.get("enabled", True)
        if isinstance(enabled, str):
            enabled = enabled.strip().lower() not in ("false", "0", "no", "")
        return cls(
            kind=kind,
            trigger=trigger,
            # Only the trigger is stripped; replacement whitespace is meaningful.
            replacement=str(data.get("replacement", "")),
            enabled=bool(enabled),
            notes=str(data.get("notes", "")),
        )


def normalise(text: str) -> str:
    """Case- and whitespace-insensitive key for matching and conflict detection.

    NFKC keeps visually identical Unicode spellings from being treated as
    different triggers.
    """
    folded = unicodedata.normalize("NFKC", text).casefold()
    return " ".join(folded.split())


@dataclass(frozen=True)
class Applied:
    """One transformation that fired. Surfaced so the user can see and undo it."""

    kind: EntryKind
    trigger: str
    replacement: str


@dataclass(frozen=True)
class ProcessedText:
    """The result of processing, keeping the original for reversibility."""

    text: str
    original: str
    applied: tuple[Applied, ...] = ()

    @property
    def changed(self) -> bool:
        return bool(self.applied)


@dataclass(frozen=True)
class Conflict:
    trigger: str
    kinds: tuple[EntryKind, ...]
    reason: str


class Vocabulary:
    """An in-memory, immediately-effective set of entries.

    Changes apply to the next dictation with no restart: the engine holds this
    object and re-reads it each turn.
    """

    def __init__(self, entries: list[Entry] | None = None) -> None:
        self._entries: list[Entry] = []
        self._matchers: dict[EntryKind, re.Pattern | None] = {}
        for entry in entries or []:
            self.add(entry)

    # -- collection -----------------------------------------------------------

    @property
    def entries(self) -> list[Entry]:
        return list(self._entries)

    def __len__(self) -> int:
        return len(self._entries)

    def _invalidate(self) -> None:
        self._matchers = {}

    def find(self, kind: EntryKind, trigger: str) -> Entry | None:
        key = normalise(trigger)
        for entry in self._entries:
            if entry.kind is kind and entry.key == key:
                return entry
        return None

    def add(self, entry: Entry, *, replace: bool = False) -> None:
        """Add an entry, rejecting duplicates and cross-category conflicts."""
        existing = self.find(entry.kind, entry.trigger)
        if existing is not None:
            if not replace:
                raise VocabularyError(
                    f"a {entry.kind.value} for {entry.trigger!r} already exists"
                )
            self._entries.remove(existing)

        clash = self._cross_category_clash(entry)
        if clash is not None:
            raise VocabularyError(
                f"{entry.trigger!r} is already used as a {clash.value}; "
                "a trigger may only belong to one category"
            )

        self._entries.append(entry)
        self._invalidate()

    def _cross_category_clash(self, entry: Entry) -> EntryKind | None:
        if entry.kind is EntryKind.TERM:
            return None
        key = entry.key
        for other in self._entries:
            if other.kind in (entry.kind, EntryKind.TERM):
                continue
            if other.key == key:
                return other.kind
        return None

    def remove(self, kind: EntryKind, trigger: str) -> bool:
        entry = self.find(kind, trigger)
        if entry is None:
            return False
        self._entries.remove(entry)
        self._invalidate()
        return True

    def set_enabled(self, kind: EntryKind, trigger: str, enabled: bool) -> bool:
        entry = self.find(kind, trigger)
        if entry is None:
            return False
        self._entries[self._entries.index(entry)] = Entry(
            kind=entry.kind,
            trigger=entry.trigger,
            replacement=entry.replacement,
            enabled=enabled,
            notes=entry.notes,
        )
        self._invalidate()
        return True

    def search(self, query: str) -> list[Entry]:
        """Case-insensitive substring search over triggers and replacements."""
        needle = normalise(query)
        if not needle:
            return self.entries
        return [
            e
            for e in self._entries
            if needle in normalise(e.trigger) or needle in normalise(e.replacement)
        ]

    def conflicts(self) -> list[Conflict]:
        """Report duplicate and ambiguous triggers across the whole set."""
        found: list[Conflict] = []
        by_key: dict[str, list[Entry]] = {}
        for entry in self._entries:
            by_key.setdefault(entry.key, []).append(entry)
        for key, group in by_key.items():
            if len(group) < 2:
                continue
            kinds = tuple(e.kind for e in group)
            same_kind = len(set(kinds)) == 1
            found.append(
                Conflict(
                    trigger=group[0].trigger,
                    kinds=kinds,
                    reason=(
                        "duplicate trigger in the same category"
                        if same_kind
                        else "the same trigger is used in more than one category"
                    ),
                )
            )
        return sorted(found, key=lambda c: normalise(c.trigger))

    # -- processing -----------------------------------------------------------

    def prompt_terms(self) -> list[str]:
        """Vocabulary fed to the model's prompt/context mechanism.

        Only the desired spellings are offered -- biasing the model toward the
        *misheard* form would be counterproductive.
        """
        terms: list[str] = []
        seen: set[str] = set()
        for entry in self._entries:
            if not entry.enabled:
                continue
            value = entry.replacement if entry.kind is not EntryKind.TERM else entry.trigger
            value = value.strip()
            # Multi-line snippet bodies are not useful prompt material.
            if not value or "\n" in value:
                continue
            if normalise(value) in seen:
                continue
            seen.add(normalise(value))
            terms.append(value)
        return terms

    def prompt(self) -> str | None:
        terms = self.prompt_terms()
        return ", ".join(terms) if terms else None

    def _matcher(self, kind: EntryKind) -> re.Pattern | None:
        """Build one alternation per category, longest trigger first."""
        if kind in self._matchers:
            return self._matchers[kind]
        active = [e for e in self._entries if e.kind is kind and e.enabled]
        if not active:
            self._matchers[kind] = None
            return None
        active.sort(key=lambda e: len(e.key), reverse=True)
        parts = []
        for entry in active:
            body = r"\s+".join(re.escape(word) for word in entry.key.split())
            # Word boundaries only where the trigger's own edge is a word char,
            # so punctuation-edged triggers still match.
            left = r"\b" if entry.key[:1].isalnum() else ""
            right = r"\b" if entry.key[-1:].isalnum() else ""
            parts.append(f"{left}{body}{right}")
        pattern = re.compile("|".join(parts), re.IGNORECASE | re.UNICODE)
        self._matchers[kind] = pattern
        return pattern

    def _lookup(self, kind: EntryKind, matched: str) -> Entry | None:
        key = normalise(matched)
        for entry in self._entries:
            if entry.kind is kind and entry.enabled and entry.key == key:
                return entry
        return None

    def process(self, text: str) -> ProcessedText:
        """Apply snippets, then replacements, then aliases.

        Text produced by an earlier category is frozen: a snippet body is
        inserted verbatim and later rules cannot rewrite it. Without this,
        expanding an address snippet containing "Street" and separately having a
        "street -> St" rule would silently corrupt the saved snippet.
        """
        applied: list[Applied] = []
        #: (text, frozen) segments. Only unfrozen segments are still scanned.
        segments: list[tuple[str, bool]] = [(text, False)]

        for kind in CATEGORY_ORDER:
            pattern = self._matcher(kind)
            if pattern is None:
                continue

            rebuilt: list[tuple[str, bool]] = []
            for chunk, frozen in segments:
                if frozen:
                    rebuilt.append((chunk, True))
                    continue
                cursor = 0
                for match in pattern.finditer(chunk):
                    entry = self._lookup(kind, match.group(0))
                    if entry is None:  # normalisation drift; leave the text alone
                        continue
                    if match.start() > cursor:
                        rebuilt.append((chunk[cursor : match.start()], False))
                    rebuilt.append((entry.replacement, True))
                    applied.append(Applied(kind, entry.trigger, entry.replacement))
                    cursor = match.end()
                if cursor < len(chunk):
                    rebuilt.append((chunk[cursor:], False))
            segments = rebuilt

        return ProcessedText("".join(s for s, _ in segments), text, tuple(applied))

    # -- persistence ----------------------------------------------------------

    def to_json(self) -> str:
        return json.dumps(
            {"version": 1, "entries": [e.to_dict() for e in self._entries]},
            indent=2,
            ensure_ascii=False,
        )

    @classmethod
    def from_json(cls, raw: str) -> Vocabulary:
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise VocabularyError(f"the vocabulary file is not valid JSON: {exc}") from exc
        if not isinstance(data, dict) or not isinstance(data.get("entries"), list):
            raise VocabularyError("the vocabulary file is missing an 'entries' list")
        vocab = cls()
        for index, item in enumerate(data["entries"], start=1):
            if not isinstance(item, dict):
                raise VocabularyError(f"entry {index} is not an object")
            vocab.add(Entry.from_dict(item), replace=True)
        return vocab

    CSV_FIELDS = ("kind", "trigger", "replacement", "enabled", "notes")

    def to_csv(self) -> str:
        buffer = io.StringIO()
        writer = csv.DictWriter(buffer, fieldnames=self.CSV_FIELDS, lineterminator="\n")
        writer.writeheader()
        for entry in self._entries:
            row = entry.to_dict()
            row["enabled"] = "true" if entry.enabled else "false"
            writer.writerow(row)
        return buffer.getvalue()

    @classmethod
    def from_csv(cls, raw: str) -> Vocabulary:
        reader = csv.DictReader(io.StringIO(raw))
        if reader.fieldnames is None:
            raise VocabularyError("the CSV file is empty")
        missing = {"kind", "trigger"} - set(reader.fieldnames)
        if missing:
            raise VocabularyError(
                f"the CSV file is missing required column(s): {', '.join(sorted(missing))}"
            )
        vocab = cls()
        for index, row in enumerate(reader, start=2):  # row 1 is the header
            try:
                vocab.add(Entry.from_dict(row), replace=True)
            except VocabularyError as exc:
                raise VocabularyError(f"row {index}: {exc}") from exc
        return vocab


class VocabularyStore:
    """Local-only persistence with atomic writes and corruption recovery.

    Storage is a single JSON file under the user's profile. Nothing is uploaded,
    and no backup is written anywhere but next to the file itself.
    """

    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    @property
    def backup_path(self) -> Path:
        return self.path.with_suffix(self.path.suffix + ".corrupt")

    def load(self) -> Vocabulary:
        """Return the saved vocabulary, or an empty one.

        A corrupt file is preserved alongside (never deleted) so the user can
        recover it by hand, and dictation still starts.
        """
        if not self.path.exists():
            return Vocabulary()
        try:
            return Vocabulary.from_json(self.path.read_text(encoding="utf-8"))
        except (VocabularyError, OSError, UnicodeDecodeError) as exc:
            log.error("could not read %s (%s); starting with an empty vocabulary", self.path, exc)
            try:
                self.path.replace(self.backup_path)
            except OSError:
                log.warning("could not set the damaged file aside")
            return Vocabulary()

    def save(self, vocabulary: Vocabulary) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix(self.path.suffix + ".tmp")
        temp.write_text(vocabulary.to_json(), encoding="utf-8")
        temp.replace(self.path)  # atomic: no truncated file after a crash


class NullTextProcessor:
    """Used when no vocabulary is configured."""

    def process(self, text: str) -> ProcessedText:
        return ProcessedText(text, text, ())

    def prompt(self) -> str | None:
        return None
