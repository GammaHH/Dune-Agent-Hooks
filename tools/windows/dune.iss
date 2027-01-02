; Per-user installer shell. All decisions live in setup_dune.py, which has its own tests.
; Compiled only by tools/release/build_release.py, which supplies every define.
#define AppName "Dune"
[Setup]
AppId={{7B0E3C55-6E0D-4C3B-9B0A-D15713A2C0DE}
AppName={#AppName}
AppVersion={#Version}
AppVerName={#AppName} {#Version}
AppPublisher=GammaHH
AppPublisherURL=https://github.com/GammaHH/Dune-Agent-Hooks
VersionInfoVersion={#NumericVersion}
VersionInfoProductTextVersion={#Version}
DefaultDirName={localappdata}\Programs\Dune
DisableProgramGroupPage=yes
DisableDirPage=yes
DisableReadyPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64os
ArchitecturesInstallIn64BitMode=x64os
MinVersion=10.0.17763
SetupMutex=DuneSetup-7B0E3C55
CloseApplications=no
RestartApplications=no
ChangesEnvironment=yes
UninstallDisplayName={#AppName} {#Version}
OutputDir={#Output}
OutputBaseFilename={#BaseName}
Compression=lzma2/max
SolidCompression=yes
TimeStampsInUTC=yes
TouchDate={#TouchDate}
TouchTime={#TouchTime}
WizardStyle=modern

[Files]
; A version folder is immutable. Python code decides at uninstall time whether hooks still need it.
Source: "{#Payload}\*"; DestDir: "{app}\versions\{#Id}"; Flags: recursesubdirs createallsubdirs onlyifdoesntexist uninsneveruninstall touch

[Code]
var
  Failed: Boolean;
  Notes: String;

{ Lines keep their Unicode text. A TStringList would convert them to the system ANSI code page. }
function RunSetup(Folder, Arguments: String; var Lines: TArrayOfString): Boolean;
var
  Code: Integer;
  ResultFile: String;
begin
  ResultFile := ExpandConstant('{tmp}\dune-result.txt');
  DeleteFile(ResultFile);
  SetArrayLength(Lines, 0);
  Result := Exec(Folder + '\runtime\python.exe', '-I -B -X utf8 "' + Folder + '\setup_dune.py" ' + Arguments +
    ' --app "' + ExpandConstant('{app}') + '" --result "' + ResultFile + '"', Folder, SW_HIDE, ewWaitUntilTerminated, Code)
    and (Code = 0);
  LoadStringsFromFile(ResultFile, Lines);
end;

function Joined(Lines: TArrayOfString): String;
var
  Index: Integer;
begin
  Result := '';
  for Index := 0 to GetArrayLength(Lines) - 1 do
    Result := Result + Lines[Index] + #13#10;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Folder: String;
  Lines: TArrayOfString;
begin
  if CurStep = ssPostInstall then begin
    Folder := ExpandConstant('{app}\versions\{#Id}');
    Failed := not RunSetup(Folder, 'install --id "{#Id}" --version "{#Version}" --wheel "' + Folder + '\{#Wheel}"', Lines);
    Notes := Joined(Lines);
    Log('Dune setup: ' + Notes);
    if Failed then
      SuppressibleMsgBox('Dune was not activated.' #13#10 + Notes, mbError, MB_OK, IDOK);
  end;
end;

procedure CurPageChanged(CurPageID: Integer);
begin
  if (CurPageID = wpFinished) and (Notes <> '') then
    WizardForm.FinishedLabel.Caption := Notes;
end;

function GetCustomSetupExitCode: Integer;
begin
  if Failed then Result := 10 else Result := 0;
end;

function LatestFolder: String;
begin
  Result := ExpandConstant('{app}\versions\{#Id}');
end;

procedure RemoveVersion(Folder: String);
var
  Attempt: Integer;
begin
  { The interpreter that just exited can stay locked for a moment. }
  for Attempt := 1 to 20 do begin
    DelTree(Folder, True, True, True);
    if not DirExists(Folder) then begin
      Log(Format('Dune removed %s on attempt %d', [Folder, Attempt]));
      Exit;
    end;
    Sleep(500);
  end;
  Log('Dune could not remove ' + Folder);
end;

procedure Withdraw;
var
  Lines: TArrayOfString;
  Index: Integer;
begin
  if not FileExists(LatestFolder + '\runtime\python.exe') then Exit;
  if not RunSetup(LatestFolder, 'uninstall', Lines) then begin
    Log('Dune uninstall refused: ' + Joined(Lines));
    SuppressibleMsgBox('Dune was not uninstalled.' #13#10 + Joined(Lines), mbError, MB_OK, IDOK);
    Abort;
  end;
  { Folder names only, so nothing outside the versions folder can be addressed. }
  for Index := 0 to GetArrayLength(Lines) - 1 do
    if (Lines[Index] <> '') and (Pos('\', Lines[Index]) = 0) and (Pos('..', Lines[Index]) = 0) and (Pos(':', Lines[Index]) = 0) then
      RemoveVersion(ExpandConstant('{app}\versions\') + Lines[Index]);
  if FileExists(ExpandConstant('{app}\RETAINED.txt')) then
    SuppressibleMsgBox('Some runtime files were kept because hooks may still use them. See ' +
      ExpandConstant('{app}\RETAINED.txt'), mbInformation, MB_OK, IDOK);
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  { After the user confirmed, before anything is removed. Abort keeps the installation registered. }
  if CurUninstallStep = usUninstall then
    Withdraw;
  if CurUninstallStep = usPostUninstall then begin
    RemoveDir(ExpandConstant('{app}\versions'));
    RemoveDir(ExpandConstant('{app}\bin'));
    RemoveDir(ExpandConstant('{app}'));
  end;
end;
