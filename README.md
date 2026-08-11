# Voice Dictation Tool

A local Windows dictation app. Press a shortcut, speak, and the text lands in
whatever you were typing in. Speech, transcripts, vocabulary, and snippets stay
on your machine.

> ## ⚠️ Verification status
>
> The session engine, insertion logic, vocabulary system, settings, shortcuts,
> and autostart logic are covered by 256 automated tests that run on any OS.
>
> **The Windows-specific parts have never been run on Windows.** That means the
> focus/clipboard/injection adapters, the tray icon, the overlay window, the
> settings and dictionary windows, the PyInstaller build, and the installer are
> all unverified. The first person to run this on Windows is testing it for the
> first time. See "What is and isn't verified" below, and follow
> [TESTING-WINDOWS.md](TESTING-WINDOWS.md) to validate it.

## Features

- **100% local**: no API calls, no account, no telemetry, no sync. The only
  network use in the product is openai-whisper downloading the speech model once.
- **Tray app with a compact overlay** showing idle, listening, processing,
  success, and failure, plus a recording timer and input-level meter.
- **Safe insertion**: pastes as one Unicode string (so accents, emoji, and
  multiline text survive), and refuses to type if you switched applications
  mid-dictation.
- **Recovery**: copy last transcript, reinsert last transcript, and undo.
- **Recent transcript drawer**: keeps up to five transcripts in memory for
  one-click copying; previews are single-line and the complete text is copied.
- **Personal dictionary and snippets**: names, acronyms, phonetic aliases,
  `heard -> desired` replacements, and voice-triggered snippets that keep their
  exact formatting.
- **Configurable shortcuts** for push-to-talk, toggle dictation, cancel, copy
  last, and reinsert last, with conflict detection.

Latency depends on your machine, the model, and utterance length. No number is
published here because none has been measured on this build.

## Requirements

- Windows 10/11
- Python 3.10+ (only if running from source)
- A microphone

## Installation

### From source

```cmd
setup.bat
python dictation.py
```

For the tray icon and focus verification, also install the optional extras:

```cmd
pip install pystray Pillow pywin32
```

Without them the app still runs: it falls back to a plain status window and to
clipboard-only delivery.

### Building a standalone app

```cmd
packaging\build.bat
```

This produces `dist\VoiceDictation\VoiceDictation.exe`, which runs without a
Python installation. If [Inno Setup](https://jrsoftware.org/isdl.php) is on your
PATH, it also builds a per-user installer in `dist\installer\` (no administrator
rights needed). Neither the build script nor the installer has ever been run.

Code signing is deliberately not configured. It requires a certificate the
project does not have and must not create on its own.

## Usage

1. Press **Ctrl+Win** to start recording.
2. Speak.
3. Press **Ctrl+Win** again to stop.
4. The text is inserted where your cursor was.

Default shortcuts:

| Action | Shortcut |
|---|---|
| Toggle dictation | `Ctrl+Win` |
| Push to talk (hold) | `Ctrl+Alt+Space` |
| Cancel | `Ctrl+Alt+X` |
| Copy last transcript | `Ctrl+Alt+C` |
| Reinsert last transcript | `Ctrl+Alt+V` |

All of them are rebindable in **Settings**, reachable from the tray icon.
Conflicts and Windows-reserved combinations are rejected before saving.

### When something goes wrong

- **You clicked into another app while dictating.** Nothing is typed. The
  transcript goes to your clipboard, and you can paste it or use *reinsert last
  transcript*. This is intentional: silently typing into the wrong window is the
  failure mode this app works hardest to avoid.
- **Insertion failed.** Your words are kept and left on the clipboard. The
  overlay says so.
- **You dictated into the wrong place anyway.** *Undo last insertion* asks the
  application to undo. It only fires if that application still has focus.

## Dictionary and snippets

Open **Dictionary & snippets** from the tray icon. Four kinds of entry:

| Kind | Purpose |
|---|---|
| Snippet | A voice trigger expands to saved text, formatting preserved exactly |
| Replacement | Deterministic `heard text -> desired text` |
| Phonetic alias | A term the model tends to mishear |
| Term | Not replaced; only nudges the model toward the right spelling |

**Precedence** (fixed, and the same every time): snippets, then replacements,
then phonetic aliases. Within a kind, the longest trigger wins. Text produced by
a rule is frozen, so no later rule can rewrite it — a snippet is inserted exactly
as you saved it, and the result never depends on the order you added entries in.

Entries are searchable, can be enabled or disabled individually, and import and
export as JSON or CSV. Duplicate triggers, and the same trigger in two
categories, are rejected with an explanation. Changes apply to your next
dictation with no restart.

## Privacy and your data

Everything is stored locally, in `%APPDATA%\VoiceDictation\`:

| File | Contents |
|---|---|
| `settings.json` | Microphone, model, shortcuts, overlay position, preferences |
| `vocabulary.json` | Your dictionary, replacements, and snippets |
| `dictation.log` | Diagnostic log |

- Audio is held in memory for the duration of one dictation and is never written
  to disk.
- Up to five recent transcripts are retained in memory for the overlay's copy
  drawer. They disappear when the app exits and are never written to a history
  file. Turn transcript retention off in Settings to disable recovery storage.
- The text of the window you dictate into is never read. Only its window handle
  and title are used, to check that focus has not moved.
- No usage data is collected or sent.
- **Uninstalling leaves this folder in place** so you do not lose your personal
  dictionary. Delete it yourself if you want it gone.
- Snippet contents get no additional encryption beyond your Windows user account
  and its file permissions. Do not store passwords in snippets.

The application's own code contains no networking at all, and `tests/test_privacy.py`
enforces that by scanning every source file for network imports and embedded URLs.
The single exception, disclosed at first run, is openai-whisper downloading the
model file the first time you dictate.

## Model options

Set in **Settings**: `tiny.en` (default, fastest), `base.en`, `small.en`, or
`medium.en`. Larger models are more accurate and slower.

## Architecture

```
voice-dictation/
├── dictation.py                    # Entry-point shim
├── voicedictation/
│   ├── session.py                  # The only owner of session state transitions
│   ├── engine.py                   # Worker thread driving a session
│   ├── events.py                   # Commands in, events out
│   ├── ports.py                    # Audio / transcription / output / focus interfaces
│   ├── insertion.py                # Focus verification, clipboard, fallback ordering
│   ├── vocabulary.py               # Dictionary, replacements, snippets, storage
│   ├── shortcuts.py                # Parsing, canonicalisation, conflict detection
│   ├── settings.py                 # Persisted settings and file locations
│   ├── autostart.py                # Launch at login
│   ├── presentation.py             # What the overlay shows (no toolkit)
│   ├── firstrun.py                 # Readiness checks
│   ├── overlay.py, tray.py         # Windows shell widgets
│   ├── ui.py                       # Fallback window when the tray is unavailable
│   ├── manager.py                  # Settings and dictionary windows
│   ├── app.py                      # Wiring
│   └── adapters/                   # The only pyaudio/whisper/keyboard/win32 imports
├── packaging/                      # PyInstaller spec, build.bat, installer.iss
└── tests/
```

One worker thread owns the state machine, the microphone, and the model, and
talks to the UI through queues. So:

- The UI never blocks on audio shutdown or model inference.
- Two transcriptions can never overlap.
- A shortcut press is never silently dropped — it is acted on, or answered.
- Every session ends in a deterministic state and releases the microphone
  exactly once.

`session.py` owns every state transition; anything not in its table is rejected.

## What is and isn't verified

Verified by the automated suite (`python -m pytest`, 256 tests, no microphone,
model, or Windows required):

- The state machine: all valid transitions and all invalid ones.
- Engine concurrency: cancellation at each stage, microphone and model failure,
  insertion failure, rapid shortcut input, bounded shutdown, no overlapping
  inference, no orphaned audio stream.
- Insertion decisions: focus verification, refusal on focus change, paste-then-type
  fallback ordering, clipboard save/restore, transcript preservation on total
  failure, copy/reinsert/undo.
- Vocabulary: precedence, freezing, longest-match, word boundaries, Unicode,
  conflicts, import/export, malformed-file recovery, determinism.
- Settings, shortcut parsing and conflicts, autostart, overlay presentation,
  first-run checks.
- No networking in first-party code.

**Not verified — needs a Windows host:**

- `adapters/windows.py`: focus capture, clipboard, paste, typing, undo.
- `adapters/audio.py` and `adapters/transcriber.py` against a real microphone
  and a real Whisper model.
- `overlay.py`, `tray.py`, `manager.py`, `ui.py`: every widget, and light/dark
  appearance.
- `autostart.py`'s real registry backend.
- `packaging/`: the build, the installer, install/upgrade/uninstall.
- End-to-end dictation into real applications, and therefore all latency,
  per-application insertion behaviour, and Unicode-in-practice claims.

## Running the tests

```cmd
pip install pytest
python -m pytest
```

## Troubleshooting

**Global shortcuts do nothing.** The `keyboard` library sometimes needs
administrator rights. Note that the app cannot insert into elevated windows
(Task Manager, admin terminals) unless it is elevated too; it falls back to the
clipboard there by design.

**Microphone not detected.** Settings → Privacy & security → Microphone, and
allow desktop apps.

**PyAudio will not install.** `pip install pipwin && pipwin install pyaudio`.

## License

MIT License - free for personal and commercial use.
