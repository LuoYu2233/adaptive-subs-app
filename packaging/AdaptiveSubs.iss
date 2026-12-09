#ifndef MyAppVersion
  #define MyAppVersion "0.6.0"
#endif

[Setup]
AppId={{9F4C2B7E-3D1A-4E8B-A219-8D6E4C0B5A11}
AppName=Adaptive Subs
AppVersion={#MyAppVersion}
AppVerName=Adaptive Subs {#MyAppVersion}
AppPublisher=Adaptive Subs
AppPublisherURL=https://github.com/LuoYu2233/adaptive-subs-app
AppSupportURL=https://github.com/LuoYu2233/adaptive-subs-app/issues
AppUpdatesURL=https://github.com/LuoYu2233/adaptive-subs-app/releases
PrivilegesRequired=lowest
DefaultDirName={localappdata}\AdaptiveSubs\App
DefaultGroupName=Adaptive Subs
DisableProgramGroupPage=yes
OutputDir=..\release
OutputBaseFilename=AdaptiveSubs-Setup
SetupIconFile=..\app\web\assets\icon.ico
UninstallDisplayIcon={app}\AdaptiveSubs.exe
UninstallDisplayName=Adaptive Subs
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=force

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式 (Create a desktop shortcut)"; GroupDescription: "快捷方式:"

[Files]
Source: "..\build\dist\AdaptiveSubs\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\release\AdaptiveSubs-Windows\浏览器插件\*"; DestDir: "{app}\浏览器插件"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\release\AdaptiveSubs-Windows\使用说明.txt"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\Adaptive Subs"; Filename: "{app}\AdaptiveSubs.exe"
Name: "{autoprograms}\Adaptive Subs 使用说明"; Filename: "{app}\使用说明.txt"
Name: "{autoprograms}\卸载 Adaptive Subs"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Adaptive Subs"; Filename: "{app}\AdaptiveSubs.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\AdaptiveSubs.exe"; Description: "立即启动 Adaptive Subs"; Flags: nowait postinstall skipifsilent
