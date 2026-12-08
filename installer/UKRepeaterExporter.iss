#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif

[Setup]
AppId={{B7C1E2A4-5D3F-4E8A-9C21-7A6F0D4E1B93}
AppName=UK Repeater Exporter
AppVersion={#AppVersion}
AppPublisher=M0JSX
DefaultDirName={autopf}\UK Repeater Exporter
DefaultGroupName=UK Repeater Exporter
DisableProgramGroupPage=yes
OutputDir=..\Output
OutputBaseFilename=UKRepeaterExporter-Setup-{#AppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequiredOverridesAllowed=dialog
UninstallDisplayIcon={app}\UKRepeaterExporter.exe

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked

[Files]
Source: "..\dist\UKRepeaterExporter.exe"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\UK Repeater Exporter"; Filename: "{app}\UKRepeaterExporter.exe"
Name: "{autodesktop}\UK Repeater Exporter"; Filename: "{app}\UKRepeaterExporter.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\UKRepeaterExporter.exe"; Description: "Launch UK Repeater Exporter"; Flags: nowait postinstall skipifsilent
