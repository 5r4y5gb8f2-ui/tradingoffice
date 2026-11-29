; Inno Setup script - built by .github/workflows/release-windows.yml
#define AppName "Trade Office Lab"
#ifndef AppVersion
  #define AppVersion "0.2.0"
#endif

[Setup]
AppId={{7E3F1B5C-2B7A-4F0E-9C61-5A1D3B9E7C42}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=Trade Office Lab
DefaultDirName={localappdata}\Programs\TradeOfficeLab
DefaultGroupName={#AppName}
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=TradeOfficeLab-Setup
SetupIconFile=icon.ico
UninstallDisplayIcon={app}\TradeOfficeLab.exe
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
DisableProgramGroupPage=yes
CloseApplications=force

[Languages]
Name: "tr"; MessagesFile: "compiler:Languages\Turkish.isl"

[Tasks]
Name: "desktopicon"; Description: "Masaüstüne kısayol oluştur"
Name: "autostart"; Description: "Windows açılınca arka planda başlat (7/24 kayıt için önerilir)"
Name: "nosleep"; Description: "Prizdeyken bilgisayar uykuya geçmesin (7/24 kayıt için önerilir)"

[InstallDelete]
; first version (KURULUM.bat) left these behind
Type: files; Name: "{userstartup}\Trade Office Lab.lnk"
Type: files; Name: "{userdesktop}\Trade Office Lab.lnk"

[Files]
Source: "..\dist\TradeOfficeLab\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\TradeOfficeLab.exe"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\TradeOfficeLab.exe"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "TradeOfficeLab"; ValueData: """{app}\TradeOfficeLab.exe"" --hidden"; Flags: uninsdeletevalue; Tasks: autostart

[Run]
Filename: "powercfg.exe"; Parameters: "/change standby-timeout-ac 0"; Flags: runhidden; Tasks: nosleep
Filename: "powercfg.exe"; Parameters: "/change hibernate-timeout-ac 0"; Flags: runhidden; Tasks: nosleep
Filename: "{app}\TradeOfficeLab.exe"; Description: "Trade Office Lab'ı şimdi aç"; Flags: nowait postinstall skipifsilent

[Code]
procedure StopRunning();
var R: Integer;
begin
  Exec('powershell.exe', '-NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { ($_.Name -like ''python*'' -and $_.CommandLine -like ''*-m app*'') -or $_.Name -eq ''TradeOfficeLab.exe'' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"',
       '', SW_HIDE, ewWaitUntilTerminated, R);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  StopRunning();
  Result := '';
end;

function InitializeUninstall(): Boolean;
begin
  StopRunning();
  Result := True;
end;
