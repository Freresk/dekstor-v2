#Requires -Version 5.1
<#
.SYNOPSIS
    Builds dist\DekstorV2.exe and, if Inno Setup is installed, the installer.
.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\build.ps1 -Installer
#>
[CmdletBinding()]
param(
    [switch]$Installer,
    [string]$InnoCompiler = ""
)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root
$Python = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) { throw "Сначала запустите .\setup.ps1" }

& $Python -m PyInstaller --version *> $null
if ($LASTEXITCODE -ne 0) {
    Write-Host "Устанавливаю PyInstaller..."
    & $Python -m pip install "pyinstaller>=6.6"
    if ($LASTEXITCODE -ne 0) { throw "Не удалось установить PyInstaller" }
}

Write-Host "Сборка one-file EXE..."
& $Python -m PyInstaller --noconfirm --clean "DekstorV2.spec"
if ($LASTEXITCODE -ne 0) { throw "PyInstaller завершился с ошибкой" }
Write-Host "EXE: $Root\dist\DekstorV2.exe" -ForegroundColor Green

if ($Installer) {
    $iscc = $InnoCompiler
    if (-not $iscc) {
        $candidates = @(
            "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
            "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
            "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe"
        )
        $iscc = $candidates | Where-Object { Test-Path $_ } | Select-Object -First 1
    }
    if (-not $iscc) {
        Write-Warning "Inno Setup 6 не найден. Установите его и повторите: .\build.ps1 -Installer"
        exit 0
    }
    Write-Host "Сборка инсталлятора..."
    & $iscc "installer\DekstorV2.iss"
    if ($LASTEXITCODE -ne 0) { throw "Inno Setup завершился с ошибкой" }
    Write-Host "Инсталлятор: $Root\installer\output" -ForegroundColor Green
}
