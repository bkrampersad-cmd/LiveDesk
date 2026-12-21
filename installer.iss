; Inno Setup script for LiveDesk.
; Build with build_installer.bat (runs ISCC.exe), or open this file in the
; Inno Setup Compiler and click Build. Run build_exe.bat first.

#define MyAppName "LiveDesk"
#define MyAppVersion "1.4.3"
#define MyAppExeName "LiveDesk.exe"

[Setup]
AppId={{2BB4FA7F-CA84-487C-82A9-11926027D816}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher=Beeran Rampersad
; Per-user install, no admin rights needed. Settings and the wallpaper
; library live separately in %LOCALAPPDATA%\LiveDesk, so updates and
; uninstalls never touch the user's wallpapers.
DefaultDirName={localappdata}\Programs\{#MyAppName}
DefaultGroupName={#MyAppName}
PrivilegesRequired=lowest
DisableProgramGroupPage=yes
OutputDir=installer_output
; Versioned name so a newer installer never overwrites an older one.
OutputBaseFilename=LiveDesk Setup v{#MyAppVersion}
Compression=lzma2
SolidCompression=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayIcon={app}\{#MyAppExeName}
SetupIconFile=icon.ico
WizardStyle=modern
; Backstop only - PrepareToInstall below asks a running copy to really quit
; first (closing LiveDesk's window just hides it to the tray).
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Additional shortcuts:"; Flags: unchecked
Name: "startup"; Description: "Start LiveDesk when I sign in (restores my wallpapers)"; GroupDescription: "Startup:"

[Files]
Source: "dist\LiveDesk\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion
Source: "LICENSE.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "README.md"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\User Manual"; Filename: "{app}\_internal\User Manual.pdf"; Check: ManualExists
Name: "{group}\License"; Filename: "{win}\notepad.exe"; Parameters: """{app}\LICENSE.md"""
Name: "{group}\Uninstall {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Registry]
; Same value the app's own Settings > "Start LiveDesk when I sign in" writes.
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "LiveDesk"; ValueData: """{app}\{#MyAppExeName}"" --tray"; Flags: uninsdeletevalue; Tasks: startup

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Launch {#MyAppName} now"; Flags: nowait postinstall skipifsilent

[UninstallRun]
; Make sure it isn't running (and the normal wallpaper is restored) before files are removed.
Filename: "{app}\{#MyAppExeName}"; Parameters: "--quit-for-update"; Flags: runhidden waituntilterminated; RunOnceId: "QuitLiveDesk"

[Code]
function ManualExists(): Boolean;
begin
  Result := FileExists(ExpandConstant('{app}\_internal\User Manual.pdf'));
end;

// Ask a running LiveDesk to really exit (the same path as tray > Exit) before
// Setup checks for locked files - closing its window only hides it to the
// tray, so Setup's own CloseApplications can't close it. Pattern ported from
// Desktop Icon Manager's installer.
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ResultCode: Integer;
  ExePath: String;
begin
  Result := '';
  ExePath := ExpandConstant('{app}\{#MyAppExeName}');
  if FileExists(ExePath) then
  begin
    Exec(ExePath, '--quit-for-update', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
    Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /IM "{#MyAppExeName}" /T', '',
      SW_HIDE, ewWaitUntilTerminated, ResultCode);
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usPostUninstall then
    RegDeleteValue(HKEY_CURRENT_USER, 'Software\Microsoft\Windows\CurrentVersion\Run', 'LiveDesk');
end;
