# Windows validation guide (TASK-315)

Everything in this app that touches Windows is **unverified**. This guide walks
through proving (or disproving) it on a real Windows machine.

Work top to bottom. Stop at the first failure in Parts 0–3 — later parts assume
the app launches. Parts 4–8 are independent; a failure in one does not block the
others.

Record what you see as you go. Part 9 says what to send back.

---

## Part 0 — Get the code onto Windows

Your Windows checkout is `C:\Users\matth\DEV\voice-dictation`. Before switching
branches, inspect it for local work and preserve anything uncommitted. Do not
assume the checkout is clean.

Open **PowerShell** (not WSL):

```powershell
cd C:\Users\matth\DEV\voice-dictation

# 1. Inspect the current branch, local edits, and configured remote.
git status --short --branch
git remote -v
```

If `git status` lists local edits, preserve them before continuing:

```powershell
git switch -c prototype-local-edits
git add -A
git commit -m "Local prototype edits before TASK-315"
```

If that branch name already exists, rerun `git switch -c` with another unused
name, such as `prototype-local-edits-2`. Do not switch branches while the edits
are still uncommitted. If the checkout is clean, skip the preservation commit.

Fetch the published TASK-315 branch from GitHub and switch to it:

```powershell
git fetch origin
git switch --track origin/task/TASK-315-slice1-session-engine
```

Confirm you have the new layout:

```powershell
dir voicedictation      # should list session.py, engine.py, insertion.py, ...
git log --oneline origin/master..HEAD  # should list the published TASK-315 work
```

If the local TASK-315 branch already exists, update it without rewriting local
work:

```powershell
git switch task/TASK-315-slice1-session-engine
git pull --ff-only
```

## Part 1 — Dependencies

Your existing `venv` already has torch, whisper, pyaudio, keyboard, and
pyperclip. **Reuse it** — a fresh install re-downloads roughly 2.5 GB of torch.
Invoke its Python executable directly so this works even when PowerShell blocks
`Activate.ps1`; changing the machine's execution policy is unnecessary.

```powershell
# Only the genuinely new packages:
.\venv\Scripts\python.exe -m pip install pystray Pillow pywin32 pytest
```

**Check:**

```powershell
.\venv\Scripts\python.exe -m pip list | findstr /I "pystray pywin32 pillow pytest"
```

This must list all four packages. If you already ran bare `pip install` after
activation failed, repeat the command above; the bare command may have installed
into the system Python instead of this virtual environment.

## Part 2 — The automated suite, on Windows

The suite passes on Linux. It has never run on Windows, and it exercises path
handling and `%APPDATA%` resolution that differ there.

```powershell
.\venv\Scripts\python.exe -m pytest -q
```

**Expected:** `256 passed`.

Any failure here is a real bug worth reporting before you touch the GUI, because
it means tested logic behaves differently on Windows than it does in CI.

## Part 3 — First launch

```powershell
.\venv\Scripts\python.exe dictation.py
```

**Check each of these:**

| # | What to check | Expected |
|---|---|---|
| 3.1 | A tray icon appears (near the clock; may be under the `^` overflow arrow) | Grey circle |
| 3.2 | **No** main window opens | Tray-only |
| 3.3 | Right-click the tray icon | Menu with Start/stop, Cancel, Copy last, Reinsert last, Undo, Dictionary & snippets, Settings, Quit |
| 3.4 | `%APPDATA%\VoiceDictation\` exists | Contains `dictation.log` |
| 3.5 | `dictation.log` has no exception traceback | Clean startup |

If pystray failed to load you get a plain status window instead of a tray icon.
That is the designed fallback, but note it — it means the tray path is untested.

The Whisper model loads lazily on the first transcription, not at application
startup. If the selected model is absent, that first dictation downloads it and
can take minutes with little visible progress. Watch `dictation.log`.

## Part 4 — The dictation matrix

This is the important part. Open **Notepad** first and click into it.

For each row: click into the target app, press **Ctrl+Win**, speak, press
**Ctrl+Win** again.

| # | Case | Say / do | Expected |
|---|---|---|---|
| 4.1 | Short speech | "hello world" | Text appears at the cursor |
| 4.2 | Long speech | Talk for ~60 seconds | All of it appears; no truncation |
| 4.3 | Silence | Say nothing, stop after 3s | Overlay says "no speech detected"; nothing typed |
| 4.4 | Background noise | Speak with music playing | Something reasonable; no crash |
| 4.5 | Punctuation | "comma period question mark" | Whatever Whisper produces (no crash) |
| 4.6 | Unicode | "café naïve résumé" | Accents intact — **not** `cafe` or `caf?` |
| 4.7 | Immediate re-dictate | Finish, then immediately start again | Second session works; no overlap |
| 4.8 | Rapid hotkey spam | Press Ctrl+Win 8 times fast | Ends in a sane state; no double insertion; no hang |
| 4.9 | Cancel while recording | Start, then Ctrl+Alt+X | Overlay shows Cancelled; nothing typed |
| 4.10 | Cancel while processing | Stop, then Ctrl+Alt+X immediately | Cancelled; nothing typed |
| 4.11 | **Focus change** | Start in Notepad, speak, click into a browser, then stop | **Nothing is typed anywhere.** Transcript on the clipboard. This is the headline safety behaviour |
| 4.12 | Reinsert | After 4.11, click into Notepad, Ctrl+Alt+V | The transcript is inserted there |
| 4.13 | Copy last | Ctrl+Alt+C, then Ctrl+V manually | Same text pastes |
| 4.14 | Undo | Dictate, then tray → Undo last insertion | The inserted text is removed |
| 4.15 | Clipboard preserved | Copy "KEEP ME", dictate, then Ctrl+V | Pastes **KEEP ME**, not the transcript |
| 4.16 | Unplug the mic | Unplug USB mic, then dictate | Clear "microphone unavailable" message; app survives |
| 4.17 | Quit while recording | Start recording, tray → Quit | Exits within ~5s; no orphaned process in Task Manager |

**Time 4.1 and 4.2** with a stopwatch, from the moment you press stop to the
moment text appears. Nobody has measured this build's latency; those two numbers
are the first real data.

### Insertion targets

Repeat just case **4.6 (Unicode)** and one multiline dictation in each:

| Target | Notes |
|---|---|
| Notepad | The baseline |
| A browser text box (Gmail, a form) | Web inputs behave differently |
| Windows Terminal / PowerShell | Terminals often reject synthetic paste |
| VS Code | Editors intercept keystrokes |
| Word or Outlook | Rich-text targets |
| An admin PowerShell (elevated) | **Expected to fail into clipboard-only** — by design, not a bug |

Note per-app quirks. Some of these will misbehave; that is what we need to know.

## Part 5 — Dictionary and snippets

Tray → **Dictionary & snippets**.

| # | Do | Expected |
|---|---|---|
| 5.1 | Add a Replacement: `get hub` → `GitHub` | Saves |
| 5.2 | Dictate "push it to get hub" | Inserts "push it to GitHub" — **no restart needed** |
| 5.3 | Add a Snippet: `sign off` → a multi-line signature | Saves with line breaks |
| 5.4 | Dictate "sign off" | The signature appears with its formatting intact |
| 5.5 | Add another Replacement with trigger `sign off` | **Rejected** with an explanation |
| 5.6 | Disable the `get hub` entry, dictate again | No longer replaced |
| 5.7 | Export to JSON, then to CSV | Both files written and readable |
| 5.8 | Import the JSON back | No duplicates, no errors |
| 5.9 | Search for "hub" | Filters the list |
| 5.10 | Corrupt `%APPDATA%\VoiceDictation\vocabulary.json` (paste in junk), restart | App starts with an empty dictionary; a `.corrupt` backup file exists |

## Part 6 — Settings, shortcuts, autostart

Tray → **Settings**.

| # | Do | Expected |
|---|---|---|
| 6.1 | Set Cancel to `Ctrl+Alt+C` (already used by Copy last) | **Rejected** — conflict named |
| 6.2 | Set a shortcut to `Alt+F4` | **Rejected** — reserved |
| 6.3 | Set a shortcut to just `a` | **Rejected** — needs a modifier |
| 6.4 | Change the model to `base.en`, save, restart | Setting persists; the new model loads |
| 6.5 | Pick a specific microphone, save, restart | Persists and is used |
| 6.6 | Tick "Start automatically", save | `VoiceDictation` appears under `HKCU\Software\Microsoft\Windows\CurrentVersion\Run` (check with `regedit`) |
| 6.7 | Untick it, save | The registry value is **gone**, not left dangling |
| 6.8 | Drag the overlay somewhere, restart | It reappears in the same place |
| 6.9 | Switch Windows to dark mode, restart | The overlay follows |
| 6.10 | Untick "Never insert if I switch applications", redo case 4.11 | Now it *does* insert into the other app |

Also confirm the overlay during recording shows a **running timer** and a
**level meter that moves when you speak**. A meter that stays empty or stays
full is a bug.

## Part 7 — Packaging

```powershell
cmd /c "call venv\Scripts\activate.bat && packaging\build.bat"
```

**Expected:** `dist\VoiceDictation\VoiceDictation.exe`.

This has never been run and is the single most likely thing to fail — PyInstaller
plus torch plus whisper's data files is a fragile combination.

| # | Check | Expected |
|---|---|---|
| 7.1 | The build completes | An exe exists |
| 7.2 | Run the exe **with the venv deactivated** | Starts with no Python environment |
| 7.3 | Dictate once from the exe | Works — this proves whisper's assets were bundled |
| 7.4 | No console window appears | It is a tray app |

If [Inno Setup](https://jrsoftware.org/isdl.php) is installed, `build.bat` also
produces `dist\installer\`. Then:

| # | Check | Expected |
|---|---|---|
| 7.5 | Run the installer | Installs without an admin prompt |
| 7.6 | Launch from the Start menu | Runs |
| 7.7 | Re-run the installer over itself | Upgrades cleanly |
| 7.8 | Uninstall | App gone; the Run key entry gone |
| 7.9 | After uninstall, check `%APPDATA%\VoiceDictation\` | **Still there** — your dictionary is deliberately kept |

## Part 8 — Privacy spot-check

Optional but worth doing once. With the app running and idle, open
**Resource Monitor → Network**, then dictate.

**Expected:** `VoiceDictation` / `python.exe` makes no network connections —
except the very first run of a new model, which downloads it.

## Part 9 — What to send back

For anything that fails:

1. The part and case number (e.g. "4.11").
2. What you expected vs what happened.
3. The relevant slice of `%APPDATA%\VoiceDictation\dictation.log` — full
   traceback if there is one.
4. For insertion problems: which application, and whether text went nowhere,
   went to the wrong place, or came out corrupted.

Also send, even if nothing fails:

- The two latency numbers from 4.1 and 4.2.
- The per-application results from the insertion-targets table.
- Whether Part 2 gave a clean `256 passed`.

Paste it all back into the session and I will fix from there.
