; Windows installer for the desktop app (Inno Setup 6).
; Built automatically by .github/workflows/build-desktop.yml. To build by hand on Windows:
;   1. cd frontend && npm run build
;   2. cd ..\desktop && pyinstaller ftc_analyzer.spec --noconfirm
;   3. "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" /DAppVersion=0.2.0 installer.iss
; Output: desktop\Output\FTC-Video-Analyzer-Setup-<version>.exe

#ifndef AppVersion
  #define AppVersion "0.3.0"
#endif
#define AppName "FTC Video Analyzer"
#define AppExe "FTC Video Analyzer.exe"

[Setup]
AppId={{8C3E3B6E-4A3B-4F8E-9E3C-16311F7C0A11}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=FTC Video Analyzer
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
; Installs for the current user only, so no administrator password is needed (good for school laptops).
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=Output
OutputBaseFilename=FTC-Video-Analyzer-Setup-{#AppVersion}
SetupIconFile=assets\icon.ico
UninstallDisplayIcon={app}\{#AppExe}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"

[Files]
Source: "dist\{#AppName}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "Open {#AppName} now"; Flags: nowait postinstall skipifsilent

; Videos and the database live in %APPDATA%\FTC Video Analyzer and are NOT removed on uninstall,
; so reinstalling or updating never loses a team's data.
