; Function Mouse 一键安装脚本（Inno Setup 6.5+）
;
; 版本号由 build_installer.py 通过 /dMyAppVersion 注入，唯一来源是
; core/config.py 的 APP_VERSION，避免脚本与实际程序版本不同步。
; 本文件必须保存为 UTF-8 with BOM，否则中文会乱码。

#ifndef MyAppVersion
  #define MyAppVersion "1.3.0"
#endif
; 待打包的程序目录。手工编译时使用默认 dist\FunctionMouse；
; build_installer.py 会通过 /dSourceDir 指向每次构建的全新暂存目录。
#ifndef SourceDir
  #define SourceDir "dist\FunctionMouse"
#endif
#define MyAppName "Function Mouse"
#define MyAppExe "FunctionMouse.exe"
#define MyAppPublisher "2199816672"
#define MyAppURL "https://github.com/2199816672/fuction_mouse"

[Setup]
; 固定 AppId 是"覆盖升级"的关键：相同 ID 的已安装版本会被识别为升级，
; 自动沿用原安装目录、保留用户数据，并写入新的卸载信息。
AppId={{B4F6C2A8-1D73-4E59-9A0C-6E2B85F31D47}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} v{#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}/issues
AppUpdatesURL={#MyAppURL}/releases
VersionInfoVersion={#MyAppVersion}.0
VersionInfoCompany={#MyAppPublisher}
VersionInfoProductName={#MyAppName}
VersionInfoProductVersion={#MyAppVersion}.0
VersionInfoDescription={#MyAppName} 安装程序

; 用户级安装：双击即可安装，不弹 UAC；目录始终可写，配置 / 模板 /
; 录像能直接保存在程序目录（与免安装版行为一致）。
PrivilegesRequired=lowest
DefaultDirName={localappdata}\Programs\FunctionMouse
DefaultGroupName=Function Mouse
DisableDirPage=auto
DisableProgramGroupPage=yes
AllowNoIcons=yes

SetupIconFile=assets\icons.ico
UninstallDisplayIcon={app}\{#MyAppExe}
UninstallDisplayName={#MyAppName} v{#MyAppVersion}
WizardStyle=modern
ShowLanguageDialog=no

Compression=lzma2/max
SolidCompression=yes
OutputDir=dist\installer
OutputBaseFilename=FunctionMouse-Setup-v{#MyAppVersion}

; 升级时自动关闭正在运行的旧版本，避免 DLL 被占用导致覆盖失败
CloseApplications=yes
RestartApplications=no
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
; 简体中文语言包由 kira-96 维护（MIT），许可见 packaging/ChineseSimplified.LICENSE.txt
Name: "chinesesimplified"; MessagesFile: "packaging\ChineseSimplified.isl"

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "附加任务:"; Flags: unchecked

[Files]
; 只打包程序本体。运行时生成的 config.json / templates / records / models
; 绝不能进入安装清单：一旦被登记，覆盖升级会用包内默认配置覆盖用户设置
; （ignoreversion），卸载时还会被当作安装文件删掉。
; build_installer.py 会先把这些文件移出源目录；这里的 Excludes 是第二道保险。
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs; Excludes: "config.json, config.json.*, templates\*, records\*, models\*, *.log, *.pyc"

[Icons]
Name: "{group}\Function Mouse"; Filename: "{app}\{#MyAppExe}"
Name: "{group}\卸载 Function Mouse"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Function Mouse"; Filename: "{app}\{#MyAppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExe}"; Description: "立即启动 Function Mouse"; Flags: nowait postinstall skipifsilent

[Code]
// 应用内一键升级启动安装包时带 /RESTARTAPP=1；静默安装完成后自动拉起新版本。
// 用 ssDone + Exec 而不是 [Run] 的 postinstall：后者在静默模式下不保证执行。
function RestartAfterUpgrade(): Boolean;
begin
  Result := CompareText(ExpandConstant('{param:RESTARTAPP|0}'), '1') = 0;
end;

// 应用内升级时，旧主进程刚从 app.exec() 返回、解释器还没清理完，exe 的文件
// 映射可能仍然存在。先等几秒让它彻底退出，CloseApplications / 覆盖文件才不会
// 抢锁。只有带 /RESTARTAPP=1 的静默升级才会等待，正常安装不受影响。
function InitializeSetup(): Boolean;
begin
  Result := True;
  if RestartAfterUpgrade() then
    Sleep(3000);
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  ErrorCode: Integer;
begin
  if (CurStep = ssDone) and RestartAfterUpgrade() then
  begin
    // 升级前若是开机自启（--minimized 托盘运行），重启后保持同样的启动方式。
    // 启动失败只写日志，不在静默安装里弹窗阻塞。
    if not Exec(ExpandConstant('{app}\{#MyAppExe}'),
                ExpandConstant('{param:RESTARTARGS|}'),
                ExpandConstant('{app}'), SW_SHOWNORMAL, ewNoWait, ErrorCode) then
      Log('升级后自动启动失败, ErrorCode=' + IntToStr(ErrorCode));
  end;
end;

// 卸载后清掉开机自启注册表项，避免残留一条指向已删除 exe 的启动命令。
// 使用 Inno Setup 原生注册表 API，不依赖外部 reg.exe（部分安全策略会拦截它）。
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usPostUninstall then
    RegDeleteValue(HKEY_CURRENT_USER,
      'Software\Microsoft\Windows\CurrentVersion\Run', 'Function Mouse');
end;
