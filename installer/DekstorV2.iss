; Inno Setup 6 installer for Dekstor V2 (per-user, no admin required)
#define MyAppName "Dekstor V2"
#define MyAppVersion "2.13.0"
#define MyAppPublisher "Dekstor"
#define MyAppExeName "DekstorV2.exe"
#define MyAppId "{{7E6F8C0E-3C7A-4E55-9F8B-3D6A8E2B41C7}"

[Setup]
AppId={#MyAppId}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={localappdata}\Programs\DekstorV2
DefaultGroupName=Dekstor V2
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64
OutputDir=output
OutputBaseFilename=DekstorV2-Setup-{#MyAppVersion}
SetupIconFile=..\assets\dekstor.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no
AppMutex=DekstorV2.SingleInstance.v2
VersionInfoVersion={#MyAppVersion}.0
VersionInfoCompany={#MyAppPublisher}
VersionInfoDescription=Установщик Dekstor V2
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
Source: "..\dist\DekstorV2.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "payload\vosk-model-small-ru-0.22\*"; DestDir: "{app}\vosk-model-small-ru-0.22"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "payload\piper\*"; DestDir: "{app}\piper"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "payload\vad\*"; DestDir: "{app}\vad"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\USER_GUIDE.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\THIRD_PARTY_NOTICES.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\assets\dekstor.ico"; DestDir: "{app}"; Flags: ignoreversion
Source: "uninstall.ps1"; DestDir: "{app}"; Flags: ignoreversion
Source: "install-registry.ps1"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\Dekstor V2"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\Руководство пользователя"; Filename: "{app}\USER_GUIDE.md"
Name: "{group}\Удалить Dekstor V2"; Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\uninstall.ps1"""; IconFilename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\Dekstor V2"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "DekstorV2"; ValueData: """{app}\{#MyAppExeName}"" --minimized"; Flags: uninsdeletevalue; Tasks: autostart

[Run]
Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\install-registry.ps1"" -AppPath ""{app}"""; Flags: runhidden
Filename: "{app}\{#MyAppExeName}"; Description: "Запустить Dekstor V2"; Flags: nowait postinstall skipifsilent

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
  if FileExists(ExpandConstant('{userappdata}\DekstorV2\config.json')) then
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
    WizardForm.StatusLabel.Caption := 'Установка Dekstor V2…';
  end;
  if CurStep = ssPostInstall then
  begin
    WriteSetupDefaults;
  end;
end;
