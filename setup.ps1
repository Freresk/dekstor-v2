#Requires -Version 5.1
<#
.SYNOPSIS
    Reproducible developer setup for Dekstor V2 (no DeepSeek Harness required).
.DESCRIPTION
    Creates .venv, installs runtime dependencies and, unless -SkipVoice is used,
    the optional Vosk / sounddevice / pyttsx3 / Edge-TTS voice stack.
.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\setup.ps1
.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\setup.ps1 -Dev -SkipVoice
#>
[CmdletBinding()]
param(
    [switch]$Dev,
    [switch]$SkipVoice,
    [string]$Python = ""
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root
$Venv = Join-Path $Root ".venv"
$VenvPython = Join-Path $Venv "Scripts\python.exe"

function Test-Python {
    param([string]$Exe, [string[]]$Prefix)
    try {
        $version = & $Exe @Prefix -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')" 2>$null
        if ($LASTEXITCODE -ne 0) { return $null }
        $parts = $version.Trim().Split(".")
        if ([int]$parts[0] -eq 3 -and [int]$parts[1] -ge 11) { return $version.Trim() }
    } catch { return $null }
    return $null
}

function Find-Python {
    if ($Python) {
        $version = Test-Python -Exe $Python -Prefix @()
        if (-not $version) { throw "Указанный Python не найден или он старше 3.11: $Python" }
        return @{ Exe = $Python; Prefix = @(); Version = $version }
    }
    $candidates = @(
        @{ Exe = "py"; Prefix = @("-3.13") },
        @{ Exe = "py"; Prefix = @("-3.12") },
        @{ Exe = "py"; Prefix = @("-3.11") },
        @{ Exe = "python"; Prefix = @() }
    )
    foreach ($candidate in $candidates) {
        $version = Test-Python -Exe $candidate.Exe -Prefix $candidate.Prefix
        if ($version) { return @{ Exe = $candidate.Exe; Prefix = $candidate.Prefix; Version = $version } }
    }
    throw "Python 3.11+ x64 не найден. Установите Python 3.11–3.13 с python.org и повторите запуск."
}

Write-Host "Dekstor V2 — подготовка окружения" -ForegroundColor Cyan

if (-not (Test-Path $VenvPython)) {
    $base = Find-Python
    Write-Host "Использую Python $($base.Version) ($($base.Exe) $($base.Prefix -join ' '))"
    & $base.Exe @($base.Prefix) -m venv $Venv
    if ($LASTEXITCODE -ne 0) { throw "Не удалось создать .venv" }
} else {
    Write-Host "Использую существующий .venv"
}

& $VenvPython -m pip --version *> $null
if ($LASTEXITCODE -ne 0) {
    Write-Host "pip отсутствует в .venv, пробую ensurepip..." -ForegroundColor Yellow
    & $VenvPython -m ensurepip --upgrade
    if ($LASTEXITCODE -ne 0) {
        throw "В .venv нет pip. Удалите .venv и повторите setup.ps1 (рекомендуется Python 3.11–3.13)."
    }
}

Write-Host "Обновляю pip / wheel / setuptools..."
& $VenvPython -m pip install --upgrade pip wheel setuptools
if ($LASTEXITCODE -ne 0) { throw "Не удалось обновить pip" }

Write-Host "Устанавливаю базовые зависимости..."
& $VenvPython -m pip install -r (Join-Path $Root "requirements.txt")
if ($LASTEXITCODE -ne 0) {
    throw "Установка requirements.txt не удалась. Проверьте сеть и Python x64 (3.11–3.13 рекомендуется)."
}

if (-not $SkipVoice) {
    Write-Host "Устанавливаю голосовой стек (Vosk, sounddevice, pyttsx3, Edge-TTS)..."
    & $VenvPython -m pip install -r (Join-Path $Root "requirements-voice.txt")
    if ($LASTEXITCODE -ne 0) {
        Write-Warning "Голосовой стек установлен не полностью. Текст, SAPI5 и остальные функции продолжат работать."
        Write-Warning "Для Vosk используйте Python 3.11–3.13 (готовые wheel) и повторите setup.ps1 -SkipVoice; затем pip install vosk sounddevice."
    } else {
        $model = Join-Path $env:APPDATA "DekstorV2\models\vosk-model-ru-0.42"
        if (-not (Test-Path $model)) {
            Write-Host ""
            Write-Host "Модель Vosk не найдена." -ForegroundColor Yellow
            Write-Host "Скачайте vosk-model-ru-0.42 с https://alphacephei.com/vosk/models"
            Write-Host "и распакуйте в: $model"
            Write-Host "Либо запустите: powershell -File .\scripts\download-vosk-model.ps1"
        }
    }
}

if ($Dev) {
    Write-Host "Устанавливаю dev-зависимости..."
    & $VenvPython -m pip install pytest pytest-qt ruff
    if ($LASTEXITCODE -ne 0) { Write-Warning "Не удалось установить dev-зависимости." }
}

Write-Host ""
Write-Host "Готово." -ForegroundColor Green
Write-Host "Запуск: .\run.ps1"
Write-Host "Тесты:  .\.venv\Scripts\python.exe -m pytest"
Write-Host "Сборка: .\build.ps1"
