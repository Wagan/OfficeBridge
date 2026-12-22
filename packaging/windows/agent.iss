; Author: Vagan Sarukhanov
; Company: Magnetoring LLC (Armenia)
; Email: vagan@magnetoring.am
; Date: 21.12.2026
#define Product "OfficeBridge Agent"
#define Publisher "Magnetoring LLC (Armenia)"
#define Binary "OfficeBridgeAgent.exe"
#define Target "{localappdata}\Programs\OfficeBridge Agent"
#define RunKey "Software\Microsoft\Windows\CurrentVersion\Run"

[Setup]
AppId=Magnetoring.OfficeBridge.Agent
AppName={#Product}
AppVersion={#AgentVersion}
AppPublisher={#Publisher}
AppComments=Author: Vagan Sarukhanov | Company: {#Publisher} | Email: vagan@magnetoring.am
VersionInfoCompany={#Publisher}
VersionInfoDescription=Author: Vagan Sarukhanov | Email: vagan@magnetoring.am
VersionInfoProductName={#Product}
VersionInfoVersion={#AgentVersion}.0
VersionInfoProductVersion={#AgentVersion}.0
VersionInfoTextVersion={#AgentVersion}
VersionInfoProductTextVersion={#AgentVersion}
SetupArchitecture=x64
ArchitecturesAllowed=x64os
PrivilegesRequired=lowest
DefaultDirName={#Target}
DisableDirPage=yes
UsePreviousAppDir=no
DisableProgramGroupPage=yes
UninstallDisplayIcon={app}\{#Binary}
OutputBaseFilename=OfficeBridge-Agent-{#AgentVersion}-win-x64-Setup
Compression=lzma2
SolidCompression=yes
CloseApplications=no
RestartApplications=no
WizardStyle=modern

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"
Name: "ru"; MessagesFile: "compiler:Languages\Russian.isl"
Name: "hy"; MessagesFile: "compiler:Languages\Armenian.isl"

[CustomMessages]
en.CloseAgent=Close OfficeBridge Agent before continuing.
ru.CloseAgent=Закройте OfficeBridge Agent перед продолжением.
hy.CloseAgent=Շարունակելուց առաջ փակեք OfficeBridge Agent-ը։
en.DefaultPath=Use the default per-user installation directory.
ru.DefaultPath=Используйте стандартную папку установки текущего пользователя.
hy.DefaultPath=Օգտագործեք ընթացիկ օգտատիրոջ տեղադրման լռելյայն պանակը։

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; Flags: unchecked

[Files]
Source: "{#Payload}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{userprograms}\{#Product}"; Filename: "{app}\{#Binary}"
Name: "{userdesktop}\{#Product}"; Filename: "{app}\{#Binary}"; Tasks: desktopicon

[Code]
function ProfileBusy(): Boolean;
var
  LockPath: String;
  Stream: TFileStream;
begin
  LockPath := ExpandConstant('{localappdata}\OfficeBridge\agent.lock');
  Result := False;
  if FileExists(LockPath) then begin
    try
      Stream := TFileStream.Create(LockPath, fmOpenRead or fmShareExclusive);
      Stream.Free;
    except
      Result := True;
    end;
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  if CompareText(ExpandConstant('{app}'), ExpandConstant('{#Target}')) <> 0 then
    Result := CustomMessage('DefaultPath')
  else if ProfileBusy() then
    Result := CustomMessage('CloseAgent');
end;

function InitializeUninstall(): Boolean;
begin
  Result := not ProfileBusy();
  if not Result then
    SuppressibleMsgBox(CustomMessage('CloseAgent'), mbError, MB_OK, IDOK);
end;

procedure CurUninstallStepChanged(Step: TUninstallStep);
var
  Current, Expected: String;
begin
  if Step = usPostUninstall then begin
    Expected := '"' + ExpandConstant('{app}\{#Binary}') + '" --auto';
    if RegQueryStringValue(HKCU, '{#RunKey}', 'OfficeBridgeAgent', Current) and
       (Current = Expected) then
      RegDeleteValue(HKCU, '{#RunKey}', 'OfficeBridgeAgent');
  end;
end;
