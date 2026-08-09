# PyInstaller spec for Voice Dictation.
#
# NOT executed during development (TASK-315): no Windows host was available, so
# this build has never been run. Treat the first run as unproven.
#
# Build:  pyinstaller packaging/voice-dictation.spec --noconfirm

import os

block_cipher = None

# Whisper ships its mel filterbank and tokenizer data as package files; a build
# without them starts and then fails on first transcription.
datas = []
try:
    import whisper

    assets = os.path.join(os.path.dirname(whisper.__file__), "assets")
    if os.path.isdir(assets):
        datas.append((assets, "whisper/assets"))
except ImportError:
    pass

a = Analysis(
    ["../dictation.py"],
    pathex=[".."],
    binaries=[],
    datas=datas,
    hiddenimports=[
        "pyaudio",
        "pyperclip",
        "keyboard",
        "pystray._win32",
        "PIL._tkinter_finder",
        "win32gui",
        "win32api",
        "win32process",
    ],
    hookspath=[],
    runtime_hooks=[],
    excludes=["matplotlib", "pytest"],
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="VoiceDictation",
    debug=False,
    strip=False,
    upx=False,
    # A tray application must not open a console window.
    console=False,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    name="VoiceDictation",
)
