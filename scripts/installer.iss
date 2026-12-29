; The Windows installer. Run by scripts/build_app.py, which passes Version.
; Per user: no admin rights. Saves live in %APPDATA%\raxxla-hunter and are never touched,
; not even by the uninstaller.
#define Name "Raxxla Hunter"

[Setup]
AppId={{7B0B6A53-5E0C-4C57-9C3E-6E1B7C3B0F41}
AppName={#Name}
AppVersion={#Version}
AppVerName={#Name} {#Version}
AppPublisherURL=https://raxxla.app
DefaultDirName={localappdata}\Programs\{#Name}
PrivilegesRequired=lowest
DisableProgramGroupPage=yes
DisableDirPage=auto
DisableReadyPage=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
AppMutex=RaxxlaHunterApp
CloseApplications=no
OutputDir=..\dist
OutputBaseFilename=RaxxlaHunter-Setup-{#Version}
SetupIconFile=..\static\icons\raxxla-hunter.ico
UninstallDisplayIcon={app}\{#Name}.exe
WizardStyle=modern
Compression=lzma2/max
SolidCompression=yes

[Tasks]
Name: desktopicon; Description: "Put an icon on the desktop"

[InstallDelete]
; Whatever an older version shipped and this one doesn't.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\{#Name}\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\{#Name}"; Filename: "{app}\{#Name}.exe"
Name: "{autodesktop}\{#Name}"; Filename: "{app}\{#Name}.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\{#Name}.exe"; Description: "Open {#Name}"; Flags: postinstall nowait skipifsilent
; Hunter updating itself (updates.py) passes /UPDATE=1 and expects to be opened again.
Filename: "{app}\{#Name}.exe"; Flags: nowait; Check: Updating

[Code]
function Updating: Boolean;
begin
  Result := ExpandConstant('{param:UPDATE|0}') = '1';
end;

[UninstallDelete]
Type: filesandordirs; Name: "{app}\_internal"
Type: filesandordirs; Name: "{localappdata}\raxxla-hunter\updates"
Type: filesandordirs; Name: "{localappdata}\raxxla-hunter\versions"
; The window's own browser files. Everything else in that folder is downloads worth keeping.
Type: filesandordirs; Name: "{localappdata}\raxxla-hunter\window"

[Messages]
FinishedLabel=Setup has installed [name]. It reads the journals Elite Dangerous writes while you fly.
