# Voice Dictation Tool

A lightweight, local CLI tool that captures audio via a global hotkey, transcribes it using Whisper, and immediately outputs text to the active window and clipboard.

## Features

- **100% Local**: No API calls, no telemetry, no account. All processing happens on your machine.
- **Global Hotkey**: Ctrl+Win to start/stop recording from anywhere
- **Auto-Type**: Types the transcribed text at your cursor location
- **Clipboard**: Copies the transcription before typing, so it is recoverable if insertion fails
- **Non-blocking**: Recording, transcription, and insertion run off the UI thread; the window stays responsive and dictation can be cancelled mid-session

Latency depends on your machine, the selected model, and utterance length. No
latency figure is published here because none has been measured on this build.

## Requirements

- Windows 10/11
- Python 3.8+
- Microphone access
- (Optional) NVIDIA GPU for faster transcription

## Installation

### 1. Windows Setup

Double-click `setup.bat` in Windows Explorer, or run from Command Prompt:

```cmd
cd C:\Users\matth\DEV\voice-dictation
setup.bat
```

This will:
- Create a Python virtual environment
- Install all required dependencies
- Configure the tool

### 2. WSL Integration

Add this alias to your `~/.bashrc` or `~/.zshrc`:

```bash
alias voice='cmd.exe /c start "LocalDictation" python.exe C:\\Users\\matth\\DEV\\voice-dictation\\dictation.py'
```

Then reload your shell:

```bash
source ~/.bashrc  # or source ~/.zshrc
```

## Usage

### From WSL:

```bash
voice
```

### From Windows Command Prompt:

```cmd
cd C:\Users\matth\DEV\voice-dictation
python dictation.py
```

### Recording:

1. Press **Ctrl+Win** to start recording
2. Speak clearly
3. Press **Ctrl+Win** again to stop
4. Text is copied to the clipboard and then typed at your cursor location

Press **Cancel** in the window to abandon a session while it is recording or
transcribing; nothing is inserted. If insertion fails, the transcript is kept and
shown in the window so you can paste it manually.

## Model Options

The default model is `tiny.en` (fastest, lowest accuracy). `base.en` and
`small.en` trade speed for accuracy.

The model name is set in `voicedictation/app.py`, in `build_engine()`:

```python
engine, audio = build_engine(model="base.en")
```

A settings UI for model selection is planned; today this is a source edit.

## GPU Acceleration

If you have an NVIDIA GPU, install CUDA-enabled PyTorch for faster transcription:

```cmd
pip uninstall torch
pip install torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu118
```

## Troubleshooting

### Permission Issues

If the tool can't type into certain applications (Task Manager, Admin terminals), run it as Administrator.

### Microphone Not Detected

1. Check Windows Privacy settings: Settings → Privacy → Microphone
2. Ensure Python is allowed to access the microphone
3. Set your microphone as the default recording device

### Global Hotkey Not Working

The `keyboard` library may require administrator privileges for global hotkeys. Try running as admin.

### Audio Issues

If you get audio-related errors, install PyAudio dependencies:

```cmd
pip install pipwin
pipwin install pyaudio
```

## Stopping the Tool

Press **Ctrl+C** in the terminal window to exit.

## File Structure

```
voice-dictation/
├── dictation.py                    # Entry-point shim
├── voicedictation/
│   ├── session.py                  # The only owner of session state transitions
│   ├── events.py                   # Commands in, events out (thread-boundary values)
│   ├── ports.py                    # Audio / transcription / output interfaces
│   ├── engine.py                   # Worker thread driving a session through the ports
│   ├── ui.py                       # Tkinter status window (event consumer only)
│   ├── app.py                      # Wiring and entry point
│   └── adapters/                   # The only modules importing pyaudio/whisper/keyboard
│       ├── audio.py
│       ├── transcriber.py
│       └── output.py
├── tests/                          # Runs on any OS, with fake adapters
├── requirements.txt
├── setup.bat
└── README.md
```

## Architecture

Audio capture, transcription, text delivery, and presentation sit behind explicit
interfaces (`voicedictation/ports.py`). A single worker thread owns the state
machine, the microphone, and the model, and communicates with the UI through
queues. Consequences:

- The UI thread never blocks on audio shutdown or model inference.
- Two transcriptions can never overlap, because one worker consumes one command queue.
- A hotkey press is never silently dropped: it is either acted on, or answered
  with a visible "rejected" message.
- Every session ends in a deterministic state (`complete`, `cancelled`, or
  `error`) and then settles back to `idle`, releasing the microphone exactly once.

`session.py` is the sole owner of state transitions; any transition not in its
table is rejected rather than silently allowed.

## Running the Tests

The tests use fake audio, transcription, and output adapters, so they need no
microphone, no Whisper model, and no Windows:

```cmd
pip install pytest
python -m pytest
```

## License

MIT License - Free for personal and commercial use.
