; Inno Setup script for Gırgır — Windows Installer (Turkish default + English)
; Builds Girgir-Setup.exe with Start Menu & Desktop shortcuts, per-user (no Admin password needed).

#ifndef AppVersion
  #define AppVersion "0.3.3"
#endif

[Setup]
AppId={{8F6D3C1E-9B42-4A77-B309-5E4A9D21F042}
AppName=Gırgır
AppVersion={#AppVersion}
AppVerName=Gırgır {#AppVersion}
AppPublisher=Hakkı Alp Tekin
DefaultDirName={localappdata}\Programs\Girgir
DefaultGroupName=Gırgır
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=Girgir-Setup
SetupIconFile=girgir.ico
UninstallDisplayIcon={app}\Girgir.exe
UninstallDisplayName=Gırgır — Sualtı Backscatter Temizleyici
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "turkish"; MessagesFile: "compiler:Languages\Turkish.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "..\dist\Girgir\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Gırgır"; Filename: "{app}\Girgir.exe"; IconFilename: "{app}\Girgir.exe"; Comment: "Sualtı Backscatter Temizleyici"
Name: "{autodesktop}\Gırgır"; Filename: "{app}\Girgir.exe"; IconFilename: "{app}\Girgir.exe"; Tasks: desktopicon; Comment: "Sualtı Backscatter Temizleyici"

[Run]
Filename: "{app}\Girgir.exe"; Description: "{cm:LaunchProgram,Gırgır}"; Flags: nowait postinstall skipifsilent
