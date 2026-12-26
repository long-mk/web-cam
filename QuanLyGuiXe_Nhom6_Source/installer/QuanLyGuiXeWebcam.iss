; Bo cai dat Inno Setup cho: Quan ly gui xe Webcam - Nhom 6
; - Cai theo tung nguoi dung (PrivilegesRequired=lowest), khong can quyen admin.
; - Thu muc cai dat: {localappdata}\Programs\QuanLyGuiXeWebcam (khong dung Program Files).
; - Du lieu nguoi dung (anh_vao, anh_ra, lich_su_gui_xe.csv) do ung dung tu luu tai
;   {localappdata}\QuanLyGuiXeWebcam\data (ngoai thu muc cai dat) -> khong bi xoa khi
;   cap nhat / go cai dat. Script nay KHONG co [UninstallDelete] cho du lieu nguoi dung.
; - Bien dich: "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" installer\QuanLyGuiXeWebcam.iss

#define MyAppName "Quản lý gửi xe Webcam - Nhóm 6"
#define MyAppVersion "1.0.2"
#define MyAppPublisher "Nhóm 6"
#define MyAppExeName "QuanLyGuiXe_Webcam.exe"
#define MyAppDirName "QuanLyGuiXeWebcam"
#define MyAppGroupName "Quản lý gửi xe Webcam - Nhóm 6"

[Setup]
AppId={{B6E4F0B2-7C3E-4D2A-9E31-6F5A8C1D2E47}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
VersionInfoVersion=1.0.2.0
VersionInfoProductName={#MyAppName}
VersionInfoProductVersion={#MyAppVersion}
VersionInfoCompany={#MyAppPublisher}
VersionInfoDescription=Bộ cài đặt ứng dụng Quản lý gửi xe Webcam - Nhóm 6
DefaultDirName={localappdata}\Programs\{#MyAppDirName}
DefaultGroupName={#MyAppGroupName}
DisableProgramGroupPage=yes
AllowNoIcons=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir=..
OutputBaseFilename=QuanLyGuiXeWebcam_Setup
SetupIconFile=..\icon\QuanLyGuiXeWebcam.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
UninstallDisplayName={#MyAppName}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no
UsePreviousAppDir=yes

[Languages]
Name: "default"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "..\QuanLyGuiXe_Webcam.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\README.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\icon\QuanLyGuiXeWebcam.ico"; DestDir: "{app}\icon"; Flags: ignoreversion
Source: "..\models\LICENSE"; DestDir: "{app}\licenses"; DestName: "OpenCV_Zoo_YOLOX_LICENSE.txt"; Flags: ignoreversion
Source: "..\models\README.md"; DestDir: "{app}\licenses"; DestName: "OpenCV_Zoo_YOLOX_README.md"; Flags: ignoreversion

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; IconFilename: "{app}\icon\QuanLyGuiXeWebcam.ico"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; IconFilename: "{app}\icon\QuanLyGuiXeWebcam.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent

; Khong co [UninstallDelete]: go cai dat chi xoa file da cai (thu muc {app}, shortcut,
; registry uninstall). Du lieu nguoi dung o {localappdata}\QuanLyGuiXeWebcam\data duoc giu nguyen.
