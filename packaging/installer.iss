; Inno Setup script for Voice Dictation.
;
; NOT executed during development (TASK-315). Never compiled or installed.
;
; Per-user install (no administrator rights), matching the app's design: it
; never needs elevation, and elevated target windows fall back to the clipboard.
;
; Build:  iscc packaging\installer.iss
; Requires: dist\VoiceDictation\ produced by packaging\build.bat first.

#define AppName "Voice Dictation"
#define AppVersion "0.2.0"
#define AppExe "VoiceDictation.exe"

[Setup]
AppId={{8F2C4D91-6B3A-4E27-9C15-7A0D5E3B1F84}
AppName={#AppName}
AppVersion={#AppVersion}
DefaultDirName={localappdata}\VoiceDictation
DefaultGroupName={#AppName}
OutputDir=..\dist\installer
OutputBaseFilename=VoiceDictation-{#AppVersion}-setup
PrivilegesRequired=lowest
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayIcon={app}\{#AppExe}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
; Code signing is deliberately NOT configured here. Signing requires an operator
; -supplied certificate and separate approval (TASK-315 approval gates), so no
; SignTool directive is present and no certificate is referenced.

[Files]
Source: "..\dist\VoiceDictation\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{userdesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional shortcuts:"; Flags: unchecked

[Run]
Filename: "{app}\{#AppExe}"; Description: "Start {#AppName}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Remove the launch-at-login entry the app may have written, so uninstalling
; does not leave a dangling Run key pointing at a deleted executable.
Type: filesandordirs; Name: "{app}"

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueName: "VoiceDictation"; ValueType: none; Flags: deletevalue uninsdeletevalue

; NOTE: user data (settings.json, vocabulary.json) under %APPDATA%\VoiceDictation
; is intentionally left in place on uninstall. Removing a user's personal
; dictionary and snippets without asking would be destructive.
