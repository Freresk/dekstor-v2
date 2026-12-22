$ErrorActionPreference = 'SilentlyContinue'

$app = Split-Path -Parent $MyInvocation.MyCommand.Path
$desktop = [Environment]::GetFolderPath('Desktop')
$startMenu = Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs\Dekstor 2.2 Test'
$oldStartMenu = Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs\Dekstor V3 Test'
$model = Join-Path $env:APPDATA 'DekstorV3Test\models\vosk-model-small-ru-0.22'

Get-Process DekstorV3Test -ErrorAction SilentlyContinue | Stop-Process -Force
Start-Sleep -Milliseconds 500

Remove-Item (Join-Path $desktop 'Dekstor 2.2 Test.lnk') -Force -ErrorAction SilentlyContinue
Remove-Item (Join-Path $desktop 'Dekstor V3 Test.lnk') -Force -ErrorAction SilentlyContinue
Remove-Item $oldStartMenu -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item $startMenu -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run' -Name 'DekstorV3Test' -ErrorAction SilentlyContinue
Remove-Item 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\DekstorV3Test' -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item $model -Recurse -Force -ErrorAction SilentlyContinue

# The script itself lives inside $app, so let cmd.exe delete the directory
# after PowerShell exits.
Start-Process -FilePath "$env:ComSpec" -WindowStyle Hidden -ArgumentList '/c', 'timeout /t 2 /nobreak >nul & rmdir /s /q "' + $app + '"'
