; The installer, made with Inno Setup: build.py runs it. For this user only, and nothing starts with Windows.
; An update runs it too, with /UPDATE=1. Then it asks nothing and leaves the choices as they are.
#ifndef Version
  #error build.py gives the version
#endif
#define Name "Stremio to Apple TV"
#define Exe "Stremio to Apple TV.exe"

[Setup]
AppId={{5B0F6C52-7C0E-4E55-9C55-2B1F0C9D6A41}
AppName={#Name}
AppVersion={#Version}
VersionInfoVersion={#Version}
AppPublisher=maxxam230
AppPublisherURL=https://github.com/maxxam230/stremio-to-apple-tv
PrivilegesRequired=lowest
DefaultDirName={userpf}\{#Name}
DisableDirPage=yes
DisableProgramGroupPage=yes
CloseApplications=no
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
SourceDir={#Source}
OutputDir={#Out}
OutputBaseFilename=Stremio-to-Apple-TV-Setup
SetupIconFile={#Icon}
UninstallDisplayIcon={app}\{#Exe}
WizardStyle=modern
SolidCompression=yes

[Tasks]
Name: stremio; Description: "Show the TV controls when you open Stremio with its own icon"
Name: desktop; Description: "Put an icon of this app on the desktop too"; Flags: unchecked

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{userprograms}\{#Name}"; Filename: "{app}\{#Exe}"
Name: "{userdesktop}\{#Name}"; Filename: "{app}\{#Exe}"; Tasks: desktop

[Run]
Filename: "{app}\{#Exe}"; Parameters: "--icon on"; Tasks: stremio; Check: not IsUpdate
Filename: "{app}\{#Exe}"; Parameters: "--icon off"; Tasks: not stremio; Check: not IsUpdate
Filename: "{app}\{#Exe}"; Description: "Open Stremio with the TV controls"; Flags: postinstall nowait skipifsilent
Filename: "{app}\{#Exe}"; Parameters: "--updated"; Flags: nowait; Check: IsUpdate

[UninstallRun]
Filename: "{app}\{#Exe}"; Parameters: "--uninstall"; RunOnceId: "PutBack"

[UninstallDelete]
Type: filesandordirs; Name: "{app}\_internal"
Type: files; Name: "{app}\*(previous).exe"
Type: files; Name: "{app}\*.download"
Type: dirifempty; Name: "{app}"

[Code]
function IsUpdate: Boolean;
begin
  Result := ExpandConstant('{param:UPDATE|0}') = '1';
end;

// Whether no program uses the app's own file any more, so that it can be replaced.
function IsFree(const Name: String): Boolean;
var
  F: TFileStream;
begin
  try
    F := TFileStream.Create(Name, fmOpenReadWrite or fmShareExclusive);
    F.Free;
    Result := True;
  except
    Result := False;
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  App: String;
  Code, Tries: Integer;
begin
  Result := '';
  App := ExpandConstant('{app}\{#Exe}');
  if not FileExists(App) then
    exit;
  Exec(App, '--quit', '', SW_HIDE, ewWaitUntilTerminated, Code);
  for Tries := 1 to 80 do begin
    if IsFree(App) then
      exit;
    Sleep(250);
  end;
  Result := 'Close Stremio to Apple TV first, and try again.';
  if IsUpdate then  // nobody sees that text, so the version that is there just opens again
    Exec(App, '--updated', '', SW_SHOWNORMAL, ewNoWait, Code);
end;

procedure CurUninstallStepChanged(Step: TUninstallStep);
begin
  if Step = usPostUninstall then
    if SuppressibleMsgBox('Forget your paired Apple TVs and phones too?', mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDNO) = IDYES then
      // The same file as the app uses, also when a test names another one
      DeleteFile(ExpandConstant('{%CONFIG|{userappdata}\stremio-appletv.json}'));
end;
