; Inno Setup script for Gırgır — Windows Installer (Turkish default + English)
; Builds Girgir-Setup.exe with Start Menu & Desktop shortcuts, per-user (no Admin password needed).

#ifndef AppVersion
  #define AppVersion "0.4.2"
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

[Registry]
; Register per-user "Open With -> Gırgır" (no Admin privileges required)
Root: HKCU; Subkey: "Software\Classes\Applications\Girgir.exe"; ValueType: string; ValueName: "FriendlyAppName"; ValueData: "Gırgır"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\Applications\Girgir.exe\DefaultIcon"; ValueType: string; ValueData: """{app}\Girgir.exe"",0"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\Applications\Girgir.exe\shell\open\command"; ValueType: string; ValueData: """{app}\Girgir.exe"" ""%1"""; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\Applications\Girgir.exe\SupportedTypes"; ValueType: string; ValueName: ".tif"; ValueData: ""; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\Applications\Girgir.exe\SupportedTypes"; ValueType: string; ValueName: ".tiff"; ValueData: ""; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\Applications\Girgir.exe\SupportedTypes"; ValueType: string; ValueName: ".png"; ValueData: ""; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\Applications\Girgir.exe\SupportedTypes"; ValueType: string; ValueName: ".jpg"; ValueData: ""; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\Applications\Girgir.exe\SupportedTypes"; ValueType: string; ValueName: ".jpeg"; ValueData: ""; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\Applications\Girgir.exe\SupportedTypes"; ValueType: string; ValueName: ".jpe"; ValueData: ""; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\Applications\Girgir.exe\SupportedTypes"; ValueType: string; ValueName: ".jfif"; ValueData: ""; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\Applications\Girgir.exe\SupportedTypes"; ValueType: string; ValueName: ".webp"; ValueData: ""; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\Applications\Girgir.exe\SupportedTypes"; ValueType: string; ValueName: ".avif"; ValueData: ""; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\Applications\Girgir.exe\SupportedTypes"; ValueType: string; ValueName: ".bmp"; ValueData: ""; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\Applications\Girgir.exe\SupportedTypes"; ValueType: string; ValueName: ".jp2"; ValueData: ""; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\Applications\Girgir.exe\SupportedTypes"; ValueType: string; ValueName: ".j2k"; ValueData: ""; Flags: uninsdeletekey

[Run]
Filename: "{app}\Girgir.exe"; Description: "{cm:LaunchProgram,Gırgır}"; Flags: nowait postinstall skipifsilent
