; Inno Setup script: builds FacultyAffairs-Setup.exe for Windows 10 and 11.
#define AppVersion GetEnv("APP_VERSION")
#if AppVersion == ""
  #define AppVersion "0.1.0"
#endif

[Setup]
AppId={{8C2E4F7A-3B1D-4E9A-9F0C-6A7D2B5E1C34}
AppName=Faculty Affairs - Gharyan
AppVersion={#AppVersion}
AppPublisher=Higher Institute of Science and Technology - Gharyan
DefaultDirName={autopf}\FacultyAffairs
DefaultGroupName=Faculty Affairs
OutputDir=..\dist
OutputBaseFilename=FacultyAffairs-Setup-{#AppVersion}
Compression=lzma2
SolidCompression=yes
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
PrivilegesRequired=admin
DisableProgramGroupPage=yes
SetupIconFile=app.ico
UninstallDisplayIcon={app}\app.ico
UninstallDisplayName=منظومة مكتب شؤون أعضاء هيئة التدريس

[Dirs]
; Shared data folder (database, archive, backups), writable by every Windows user of the PC.
Name: "{commonappdata}\FacultyAffairs\data"; Permissions: users-modify

[Files]
Source: "app.ico"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\dist\FacultyAffairs\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
; Shortcuts with the old system name
Type: files; Name: "{commondesktop}\منظومة شؤون أعضاء هيئة التدريس.lnk"
Type: files; Name: "{group}\منظومة شؤون أعضاء هيئة التدريس.lnk"

[Icons]
Name: "{commondesktop}\منظومة مكتب شؤون أعضاء هيئة التدريس"; IconFilename: "{app}\app.ico"; Filename: "{app}\FacultyAffairs.exe"
Name: "{group}\منظومة مكتب شؤون أعضاء هيئة التدريس"; IconFilename: "{app}\app.ico"; Filename: "{app}\FacultyAffairs.exe"
Name: "{group}\مجلد البيانات والنسخ الاحتياطية"; Filename: "{commonappdata}\FacultyAffairs\data"

[Run]
Filename: "{app}\FacultyAffairs.exe"; Description: "تشغيل المنظومة الآن"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Data is intentionally NOT deleted on uninstall.
