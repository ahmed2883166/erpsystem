#define MyAppName "AdmRail ERP v2"
#define MyAppVersion "2.0.0"
#define MyAppPublisher "AdmRail"
#define MyAppExeName "Admrail-Control-Center.cmd"
#define SourceDir GetEnv("ADMRAIL_PORTABLE_DIR")

[Setup]
AppId={{8D9A2C1F-5A7B-4F6D-9C31-ADAE1E020002}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\AdmRail ERP v2
DefaultGroupName=AdmRail ERP v2
DisableProgramGroupPage=yes
OutputDir={#SourceDir}\..\release
OutputBaseFilename=AdmRail-ERP-v2-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64
PrivilegesRequired=admin
UninstallDisplayIcon={app}\Admrail-Control-Center.cmd
SetupLogging=yes
CloseApplications=yes
RestartApplications=no
; The installer contains application binaries only. PostgreSQL is a separately managed prerequisite.

[Languages]
Name: "arabic"; MessagesFile: "compiler:Languages\Arabic.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional shortcuts:"; Flags: unchecked

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\AdmRail ERP v2\AdmRail Control Center"; Filename: "{app}\Admrail-Control-Center.cmd"; WorkingDir: "{app}"
Name: "{autoprograms}\AdmRail ERP v2\Initialize / Repair"; Filename: "{app}\Setup-Admrail.cmd"; WorkingDir: "{app}"
Name: "{autodesktop}\AdmRail ERP v2"; Filename: "{app}\Admrail-Control-Center.cmd"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\Setup-Admrail.cmd"; Description: "Open AdmRail Owner Toolkit to initialize the new installation"; Flags: postinstall shellexec skipifsilent

[UninstallRun]
; Intentionally do not stop PostgreSQL or delete the AdmRail database.

[UninstallDelete]
; Keep backend\.env and any runtime-generated data/backups intact for safety.
