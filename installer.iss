; ============================================
; Bottle2Print Installer Script
; For use with Inno Setup (https://jrsoftware.org/isinfo.php)
; ============================================

#define MyAppName "Bottle2Print"
#define MyAppVersion "1.0.0"
#define MyAppPublisher "Bottle2Print"
#define MyAppExeName "Bottle2Print.exe"

[Setup]
AppId={{B2P-KIOSK-2026-BOTTLE2PRINT}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
AllowNoIcons=yes
OutputDir=installer_output
OutputBaseFilename=Bottle2Print_Setup
SetupIconFile=
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=admin
DisableProgramGroupPage=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked
Name: "autostart"; Description: "Start Bottle2Print automatically when Windows starts (kiosk mode)"; GroupDescription: "Startup Options:"

[Files]
; Main executable
Source: "dist\Bottle2Print\Bottle2Print.exe"; DestDir: "{app}"; Flags: ignoreversion

; All files in _internal folder (dependencies, DLLs, Python runtime, logo)
Source: "dist\Bottle2Print\_internal\*"; DestDir: "{app}\_internal"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\Uninstall {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Registry]
; Auto-start on Windows boot (kiosk mode)
Root: HKLM; Subkey: "SOFTWARE\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "Bottle2Print"; ValueData: """{app}\{#MyAppExeName}"""; Flags: uninsdeletevalue; Tasks: autostart

[Run]
; Option to launch after install
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent

[Code]
// Create Bluetooth folder if it doesn't exist
procedure CurStepChanged(CurStep: TSetupStep);
var
  BluetoothFolder: String;
begin
  if CurStep = ssPostInstall then
  begin
    BluetoothFolder := ExpandConstant('{userdocs}\Bluetooth');
    if not DirExists(BluetoothFolder) then
    begin
      CreateDir(BluetoothFolder);
    end;
  end;
end;
