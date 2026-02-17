# Voice Dictation Tool

A lightweight, local CLI tool that captures audio via a global hotkey, transcribes it using Whisper, and immediately outputs text to the active window and clipboard.

## Features

- **Low Latency**: <1s from recording stop to text insertion
- **100% Local**: No API calls, all processing done on your machine
- **Global Hotkey**: Ctrl+Win to start/stop recording from anywhere
- **Auto-Type**: Automatically types transcribed text at cursor location
- **Clipboard**: Saves transcription to clipboard for manual pasting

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
4. Text is automatically typed at your cursor location and copied to clipboard

## Model Options

The default configuration uses `tiny.en` for maximum speed. You can change the model in `dictation.py`:

- `tiny.en` - Fastest, lowest accuracy (~0.5s latency)
- `base.en` - Good balance (~1s latency)
- `small.en` - Better accuracy, slower (~2s latency)

Edit line 23 in `dictation.py`:
```python
model="tiny.en",  # Change to "base.en" or "small.en"
```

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
C:\Users\matth\DEV\voice-dictation\
├── dictation.py          # Main script
├── requirements.txt      # Python dependencies
├── setup.bat            # Windows setup script
└── README.md            # This file
```

## License

MIT License - Free for personal and commercial use.
