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
InfoBeforeFile=installer_privacy.txt
VersionInfoVersion={#Version}
VersionInfoProductTextVersion={#Version}
Compression=lzma2/max
SolidCompression=yes

[Tasks]
Name: desktopicon; Description: "Put an icon on the desktop"
Name: online; Description: "Let Hunter go online, as the page before says"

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

// Unticking "online" writes the off switch in config.toml; ticking it takes out only that line.
procedure CurStepChanged(CurStep: TSetupStep);
var
  Lines: TArrayOfString;
  Kept: TStringList;
  I: Integer;
  Path, Off: String;
begin
  if (CurStep <> ssPostInstall) or Updating then
    exit;
  Off := 'network_enabled = false   # chosen in Setup';
  Path := ExpandConstant('{userappdata}\raxxla-hunter\config.toml');
  Kept := TStringList.Create;
  try
    if LoadStringsFromFile(Path, Lines) then
      for I := 0 to GetArrayLength(Lines) - 1 do
        if (Lines[I] <> Off) and (WizardIsTaskSelected('online') or (Pos('network_enabled', Trim(Lines[I])) <> 1)) then
          Kept.Add(Lines[I]);
    if not WizardIsTaskSelected('online') then
      Kept.Insert(0, Off)
    else if Kept.Count = GetArrayLength(Lines) then
      exit;
    ForceDirectories(ExtractFileDir(Path));
    SetArrayLength(Lines, Kept.Count);
    for I := 0 to Kept.Count - 1 do
      Lines[I] := Kept[I];
    SaveStringsToUTF8FileWithoutBOM(Path, Lines, False);
  finally
    Kept.Free;
  end;
end;

[UninstallDelete]
Type: filesandordirs; Name: "{app}\_internal"
Type: filesandordirs; Name: "{localappdata}\raxxla-hunter\updates"
Type: filesandordirs; Name: "{localappdata}\raxxla-hunter\versions"
; The window's own browser files. Everything else in that folder is downloads worth keeping.
Type: filesandordirs; Name: "{localappdata}\raxxla-hunter\window"

[Messages]
FinishedLabel=Setup has installed [name]. It reads the journals Elite Dangerous writes while you fly.
