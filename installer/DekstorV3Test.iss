; Inno Setup 6 installer for Dekstor V3 Test (per-user, no admin required)
#define MyAppName "Dekstor V3 Test"
#define MyAppVersion "3.0.0-alpha.23"
#define MyAppPublisher "Dekstor"
#define MyAppExeName "DekstorV3Test.exe"
#define MyAppId "{{6C7A6E58-814E-4B23-9D4D-410EC87A9959}"

[Setup]
AppId={#MyAppId}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={localappdata}\Programs\DekstorV3Test
DefaultGroupName=Dekstor V3 Test
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64
OutputDir=output
OutputBaseFilename=DekstorV3Test-Setup-{#MyAppVersion}
SetupIconFile=..\assets\dekstor.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no
AppMutex=DekstorV3Test.SingleInstance
VersionInfoVersion=3.0.0.23
VersionInfoCompany={#MyAppPublisher}
VersionInfoDescription=Установщик Dekstor V3 Test
VersionInfoProductName={#MyAppName}
SetupLogging=yes
Uninstallable=no

[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Создать ярлык на рабочем столе"; GroupDescription: "Ярлыки:"; Flags: checkedonce
Name: "autostart"; Description: "Запускать Dekstor при старте Windows"; GroupDescription: "Автозапуск:"; Flags: unchecked
Name: "wakeword"; Description: "Включить голосовое управление (wake-word «Декстор»)"; GroupDescription: "Голос:"; Flags: unchecked

[Files]
Source: "..\dist\DekstorV3Test\DekstorV3Test.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\dist\DekstorV3Test\_internal\*"; DestDir: "{app}\_internal"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "portable.flag"; DestDir: "{app}"; Flags: ignoreversion
Source: "launch-v3.cmd"; DestDir: "{app}"; Flags: ignoreversion
Source: "payload\vosk-model-small-ru-0.22\*"; DestDir: "{app}\vosk-model-small-ru-0.22"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "payload\piper\*"; DestDir: "{app}\piper"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "payload\vad\*"; DestDir: "{app}\vad"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\USER_GUIDE.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\V3_TEST_GUIDE.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\V3_MANUAL_TEST_CHECKLIST.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\V3_TEST_VERSION_PLAN.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\THIRD_PARTY_NOTICES.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\assets\dekstor.ico"; DestDir: "{app}"; Flags: ignoreversion
Source: "uninstall-v3.ps1"; DestDir: "{app}"; Flags: ignoreversion
Source: "install-registry-v3.ps1"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\Dekstor V3 Test"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{%USERPROFILE}"; IconFilename: "{app}\{#MyAppExeName}"
Name: "{group}\Руководство V3 Test"; Filename: "{app}\V3_TEST_GUIDE.md"
Name: "{group}\План V3"; Filename: "{app}\V3_TEST_VERSION_PLAN.md"
Name: "{group}\Удалить Dekstor V3 Test"; Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\uninstall-v3.ps1"""; IconFilename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\Dekstor V3 Test"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{%USERPROFILE}"; IconFilename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "DekstorV3Test"; ValueData: """{app}\{#MyAppExeName}"" --minimized"; Flags: uninsdeletevalue; Tasks: autostart

[Run]
Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\install-registry-v3.ps1"" -AppPath ""{app}"""; Flags: runhidden
Filename: "{app}\{#MyAppExeName}"; Description: "Запустить Dekstor V3 Test"; Flags: nowait postinstall skipifsilent

[Code]
var
  ThemePage: TInputOptionWizardPage;
  EnginePage: TInputOptionWizardPage;
  GenderPage: TInputOptionWizardPage;

function ThemeValue: String;
begin
  if ThemePage.Values[1] then
    Result := 'light'
  else if ThemePage.Values[2] then
    Result := 'system'
  else
    Result := 'dark';
end;

function EngineValue: String;
begin
  if EnginePage.Values[0] then
    Result := 'piper'
  else if EnginePage.Values[1] then
    Result := 'edge'
  else
    Result := 'sapi5';
end;

function GenderValue: String;
begin
  if GenderPage.Values[1] then
    Result := 'male'
  else
    Result := 'female';
end;

function BoolText(Value: Boolean): String;
begin
  if Value then
    Result := 'true'
  else
    Result := 'false';
end;

procedure WriteSetupDefaults;
var
  Json: String;
  Voice: String;
  Autostart: Boolean;
  Wake: Boolean;
begin
  // Do not overwrite settings on an upgrade or on a machine where the user
  // already configured Dekstor. Fresh installs get the installer choices.
  if FileExists(ExpandConstant('{userappdata}\DekstorV3Test\config.json')) then
    exit;

  Autostart := WizardIsTaskSelected('autostart');
  Wake := WizardIsTaskSelected('wakeword');
  if EngineValue = 'piper' then
    Voice := 'ru_RU-dmitri-medium'
  else if EngineValue = 'edge' then
  begin
    if GenderValue = 'male' then
      Voice := 'ru-RU-DmitryNeural'
    else
      Voice := 'ru-RU-SvetlanaNeural';
  end
  else
    Voice := '';

  Json := '{' + #13#10 +
    '  "general": {' + #13#10 +
    '    "theme": #34' + ThemeValue + '#34,' + #13#10 +
    '    "language": #34ru#34,' + #13#10 +
    '    "autostart": ' + BoolText(Autostart) + #13#10 +
    '  },' + #13#10 +
    '  "voice": {' + #13#10 +
    '    "wake_word_enabled": ' + BoolText(Wake) + ',' + #13#10 +
    '    "tts_enabled": true,' + #13#10 +
    '    "tts_engine": #34' + EngineValue + '#34,' + #13#10 +
    '    "tts_gender": #34' + GenderValue + '#34,' + #13#10 +
    '    "tts_voice": #34' + Voice + '#34,' + #13#10 +
    '    "speak_ai_replies": true' + #13#10 +
    '  }' + #13#10 +
    '}';
  SaveStringToFile(ExpandConstant('{app}\setup-defaults.json'), Json, False);
end;

procedure InitializeWizard;
begin
  ThemePage := CreateInputOptionPage(
    wpSelectDir,
    'Оформление',
    'Базовые настройки Dekstor',
    'Выберите тему интерфейса. Позже её можно изменить в настройках приложения.',
    True, False
  );
  ThemePage.Add('Тёмная тема');
  ThemePage.Add('Светлая тема');
  ThemePage.Add('Системная тема Windows');
  ThemePage.Values[0] := True;

  EnginePage := CreateInputOptionPage(
    ThemePage.ID,
    'Голос',
    'Синтез речи',
    'Piper — локальный мужской голос, работает офлайн. Edge-TTS требует интернет, SAPI5 — системный.',
    True, False
  );
  EnginePage.Add('Piper (локальный мужской голос, офлайн)');
  EnginePage.Add('Edge-TTS (нейроголос, интернет)');
  EnginePage.Add('SAPI5 (системный голос, офлайн)');
  EnginePage.Values[0] := True;

  GenderPage := CreateInputOptionPage(
    EnginePage.ID,
    'Тембр',
    'Голос ассистента',
    'В Piper установлен мужской голос Дмитрий. Для Edge-TTS доступны мужской и женский, для SAPI5 — установленные в Windows голоса.',
    True, False
  );
  GenderPage.Add('Женский');
  GenderPage.Add('Мужской');
  GenderPage.Values[0] := True;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssInstall then
  begin
    WizardForm.StatusLabel.Caption := 'Установка Dekstor V3 Test…';
  end;
  if CurStep = ssPostInstall then
  begin
    WriteSetupDefaults;
  end;
end;
