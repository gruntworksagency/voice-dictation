"""Slice 3/4: the settings and dictionary/snippet management windows.

NOT executed on Windows during development (TASK-315). Validation, conflict
detection, and import/export all delegate to the tested modules
(``shortcuts.py``, ``vocabulary.py``); this file is data entry only.
"""

from __future__ import annotations

import logging
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from .shortcuts import Action, ShortcutError, parse_shortcut
from .vocabulary import Entry, EntryKind, Vocabulary, VocabularyError

log = logging.getLogger(__name__)

_KIND_LABELS = {
    EntryKind.SNIPPET: "Snippet",
    EntryKind.REPLACEMENT: "Replacement",
    EntryKind.ALIAS: "Phonetic alias",
    EntryKind.TERM: "Term (prompt only)",
}


class VocabularyWindow:
    """Searchable create / edit / enable / delete plus import and export."""

    def __init__(self, root: tk.Misc, vocabulary: Vocabulary, on_change) -> None:
        self._vocab = vocabulary
        self._on_change = on_change

        self.window = tk.Toplevel(root)
        self.window.title("Dictionary & snippets")
        self.window.geometry("720x480")

        search_row = tk.Frame(self.window)
        search_row.pack(fill="x", padx=10, pady=(10, 4))
        tk.Label(search_row, text="Search:").pack(side="left")
        self._search = tk.StringVar()
        self._search.trace_add("write", lambda *_: self.refresh())
        entry = tk.Entry(search_row, textvariable=self._search)
        entry.pack(side="left", fill="x", expand=True, padx=6)

        columns = ("kind", "trigger", "replacement", "enabled")
        self.tree = ttk.Treeview(self.window, columns=columns, show="headings")
        for column, heading, width in (
            ("kind", "Type", 130),
            ("trigger", "When you say", 200),
            ("replacement", "Insert", 300),
            ("enabled", "On", 50),
        ):
            self.tree.heading(column, text=heading)
            self.tree.column(column, width=width, anchor="w")
        self.tree.pack(fill="both", expand=True, padx=10)

        buttons = tk.Frame(self.window)
        buttons.pack(fill="x", padx=10, pady=8)
        for text, command in (
            ("Add", self.add_entry),
            ("Edit", self.edit_entry),
            ("Enable/disable", self.toggle_entry),
            ("Delete", self.delete_entry),
            ("Import...", self.import_file),
            ("Export...", self.export_file),
        ):
            tk.Button(buttons, text=text, command=command).pack(side="left", padx=3)

        self.status = tk.Label(self.window, anchor="w", fg="#666")
        self.status.pack(fill="x", padx=10, pady=(0, 8))

        self.refresh()

    # -- display ---------------------------------------------------------------

    def refresh(self) -> None:
        self.tree.delete(*self.tree.get_children())
        for entry in self._vocab.search(self._search.get()):
            self.tree.insert(
                "",
                "end",
                iid=f"{entry.kind.value}:{entry.key}",
                values=(
                    _KIND_LABELS[entry.kind],
                    entry.trigger,
                    entry.replacement.replace("\n", " ⏎ "),
                    "yes" if entry.enabled else "no",
                ),
            )
        conflicts = self._vocab.conflicts()
        self.status.config(
            text=(
                f"{len(self._vocab)} entries"
                + (f" - {len(conflicts)} conflict(s): {conflicts[0].reason}" if conflicts else "")
            ),
            fg="#c62828" if conflicts else "#666",
        )

    def _selected(self) -> Entry | None:
        selection = self.tree.selection()
        if not selection:
            return None
        kind_value, key = selection[0].split(":", 1)
        return self._vocab.find(EntryKind(kind_value), key)

    def _commit(self) -> None:
        self.refresh()
        self._on_change(self._vocab)  # persists and applies without a restart

    # -- actions ---------------------------------------------------------------

    def add_entry(self) -> None:
        EntryDialog(self.window, None, self._save_entry)

    def edit_entry(self) -> None:
        entry = self._selected()
        if entry is None:
            return
        EntryDialog(self.window, entry, self._save_entry)

    def _save_entry(self, original: Entry | None, new: Entry) -> bool:
        try:
            if original is not None:
                self._vocab.remove(original.kind, original.trigger)
            self._vocab.add(new, replace=original is not None)
        except VocabularyError as exc:
            if original is not None:
                self._vocab.add(original, replace=True)  # roll back
            messagebox.showerror("Cannot save", str(exc), parent=self.window)
            return False
        self._commit()
        return True

    def toggle_entry(self) -> None:
        entry = self._selected()
        if entry is None:
            return
        self._vocab.set_enabled(entry.kind, entry.trigger, not entry.enabled)
        self._commit()

    def delete_entry(self) -> None:
        entry = self._selected()
        if entry is None:
            return
        if messagebox.askyesno(
            "Delete", f"Delete {entry.trigger!r}?", parent=self.window
        ):
            self._vocab.remove(entry.kind, entry.trigger)
            self._commit()

    def import_file(self) -> None:
        path = filedialog.askopenfilename(
            parent=self.window,
            title="Import dictionary",
            filetypes=[("JSON or CSV", "*.json *.csv"), ("All files", "*.*")],
        )
        if not path:
            return
        try:
            raw = open(path, encoding="utf-8").read()
            imported = (
                Vocabulary.from_csv(raw)
                if path.lower().endswith(".csv")
                else Vocabulary.from_json(raw)
            )
        except (VocabularyError, OSError, UnicodeDecodeError) as exc:
            messagebox.showerror("Import failed", str(exc), parent=self.window)
            return

        skipped = []
        for entry in imported.entries:
            try:
                self._vocab.add(entry, replace=True)
            except VocabularyError as exc:
                skipped.append(f"{entry.trigger}: {exc}")
        self._commit()
        if skipped:
            messagebox.showwarning(
                "Imported with conflicts",
                "These entries were not imported:\n\n" + "\n".join(skipped[:20]),
                parent=self.window,
            )

    def export_file(self) -> None:
        path = filedialog.asksaveasfilename(
            parent=self.window,
            title="Export dictionary",
            defaultextension=".json",
            filetypes=[("JSON", "*.json"), ("CSV", "*.csv")],
        )
        if not path:
            return
        try:
            payload = (
                self._vocab.to_csv()
                if path.lower().endswith(".csv")
                else self._vocab.to_json()
            )
            with open(path, "w", encoding="utf-8", newline="") as handle:
                handle.write(payload)
        except OSError as exc:
            messagebox.showerror("Export failed", str(exc), parent=self.window)


class EntryDialog:
    """Add/edit one entry. Multiline-capable, because snippet formatting matters."""

    def __init__(self, parent: tk.Misc, entry: Entry | None, on_save) -> None:
        self._original = entry
        self._on_save = on_save

        self.window = tk.Toplevel(parent)
        self.window.title("Edit entry" if entry else "Add entry")
        self.window.geometry("460x360")
        self.window.transient(parent)

        tk.Label(self.window, text="Type:").pack(anchor="w", padx=10, pady=(10, 0))
        self._kind = tk.StringVar(value=(entry.kind if entry else EntryKind.REPLACEMENT).value)
        for kind, label in _KIND_LABELS.items():
            tk.Radiobutton(
                self.window, text=label, value=kind.value, variable=self._kind
            ).pack(anchor="w", padx=20)

        tk.Label(self.window, text="When you say:").pack(anchor="w", padx=10, pady=(8, 0))
        self._trigger = tk.Entry(self.window)
        self._trigger.pack(fill="x", padx=10)
        if entry:
            self._trigger.insert(0, entry.trigger)

        tk.Label(self.window, text="Insert (exact formatting is preserved):").pack(
            anchor="w", padx=10, pady=(8, 0)
        )
        self._replacement = tk.Text(self.window, height=6, wrap="word")
        self._replacement.pack(fill="both", expand=True, padx=10)
        if entry:
            self._replacement.insert("1.0", entry.replacement)

        row = tk.Frame(self.window)
        row.pack(fill="x", pady=8)
        tk.Button(row, text="Save", command=self.save).pack(side="right", padx=10)
        tk.Button(row, text="Cancel", command=self.window.destroy).pack(side="right")

    def save(self) -> None:
        try:
            entry = Entry(
                kind=EntryKind(self._kind.get()),
                trigger=self._trigger.get().strip(),
                # No strip: leading/trailing whitespace in a snippet is intentional.
                replacement=self._replacement.get("1.0", "end-1c"),
            )
        except VocabularyError as exc:
            messagebox.showerror("Invalid entry", str(exc), parent=self.window)
            return
        if self._on_save(self._original, entry):
            self.window.destroy()


class SettingsWindow:
    """Microphone, model, shortcuts, launch at login, overlay, and privacy."""

    def __init__(self, root: tk.Misc, settings, on_save, *, microphones=()) -> None:
        self._settings = settings
        self._on_save = on_save

        self.window = tk.Toplevel(root)
        self.window.title("Settings")
        self.window.geometry("560x560")

        self._vars: dict[str, tk.Variable] = {}

        self._section("Microphone")
        self._mic = ttk.Combobox(
            self.window,
            values=["Default microphone", *[name for _, name in microphones]],
            state="readonly",
        )
        self._mic.set(settings.microphone_name or "Default microphone")
        self._mic.pack(fill="x", padx=20)
        self._microphones = list(microphones)

        self._section("Speech model")
        self._model = ttk.Combobox(
            self.window,
            values=["tiny.en", "base.en", "small.en", "medium.en"],
            state="readonly",
        )
        self._model.set(settings.model)
        self._model.pack(fill="x", padx=20)

        self._section("Shortcuts")
        self._shortcut_entries: dict[Action, tk.Entry] = {}
        current = settings.shortcut_map()
        for action in Action:
            row = tk.Frame(self.window)
            row.pack(fill="x", padx=20, pady=1)
            tk.Label(row, text=action.value.replace("_", " ").title(), width=20, anchor="w").pack(
                side="left"
            )
            field = tk.Entry(row)
            bound = current.get(action)
            field.insert(0, bound.canonical if bound else "")
            field.pack(side="left", fill="x", expand=True)
            self._shortcut_entries[action] = field

        self._section("Behaviour")
        self._check("launch_at_login", "Start automatically when I sign in")
        self._check("overlay_enabled", "Show the overlay while dictating")
        self._check("restore_clipboard", "Restore my clipboard after inserting")
        self._check(
            "require_focus_match",
            "Never insert if I switch applications while dictating (recommended)",
        )
        self._check("keep_last_transcript", "Keep the last transcript for reinsert/undo")

        tk.Label(
            self.window,
            text=(
                "Everything stays on this machine: speech, transcripts, vocabulary,\n"
                "and snippets are never uploaded. The speech model is downloaded once."
            ),
            justify="left",
            fg="#666",
        ).pack(anchor="w", padx=20, pady=(12, 0))

        row = tk.Frame(self.window)
        row.pack(fill="x", pady=12)
        tk.Button(row, text="Save", command=self.save).pack(side="right", padx=20)
        tk.Button(row, text="Cancel", command=self.window.destroy).pack(side="right")

    def _section(self, title: str) -> None:
        tk.Label(self.window, text=title, font=("Segoe UI", 10, "bold")).pack(
            anchor="w", padx=10, pady=(12, 2)
        )

    def _check(self, name: str, label: str) -> None:
        var = tk.BooleanVar(value=getattr(self._settings, name))
        self._vars[name] = var
        tk.Checkbutton(self.window, text=label, variable=var).pack(anchor="w", padx=20)

    def save(self) -> None:
        # Validate every shortcut and detect conflicts *before* mutating settings.
        from .shortcuts import ShortcutMap

        shortcuts = ShortcutMap()
        for action, field in self._shortcut_entries.items():
            text = field.get().strip()
            if not text:
                continue
            try:
                shortcuts.bind(action, text)
            except ShortcutError as exc:
                messagebox.showerror("Invalid shortcut", str(exc), parent=self.window)
                return

        chosen = self._mic.get()
        index = next((i for i, name in self._microphones if name == chosen), None)
        self._settings.microphone_index = index
        self._settings.microphone_name = "" if chosen == "Default microphone" else chosen
        self._settings.model = self._model.get()
        for name, var in self._vars.items():
            setattr(self._settings, name, bool(var.get()))
        self._settings.with_shortcuts(shortcuts)

        self._on_save(self._settings)
        self.window.destroy()


def validate_shortcut_text(text: str) -> str:
    """Used by tests and the dialog: canonical form, or raise ShortcutError."""
    return parse_shortcut(text).canonical
