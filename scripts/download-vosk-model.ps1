#Requires -Version 5.1
<#
.SYNOPSIS
    Downloads a Russian Vosk model into %APPDATA%\DekstorV2\models.
.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\scripts\download-vosk-model.ps1 -Small
#>
[CmdletBinding()]
param(
    [string]$Destination = (Join-Path $env:APPDATA "DekstorV2\models"),
    [switch]$Small,
    [string]$Url = ""
)
$ErrorActionPreference = "Stop"
$name = if ($Small) { "vosk-model-small-ru-0.22" } else { "vosk-model-ru-0.42" }
$downloadUrl = if ($Url) {
    $Url
} elseif ($Small) {
    # Alphacephei is the canonical source; Hugging Face mirror is used by the
    # installer because it is reliably reachable from this environment.
    "https://huggingface.co/localstack/vosk-models/resolve/main/vosk-model-small-ru-0.22.zip"
} else {
    "https://alphacephei.com/vosk/models/vosk-model-ru-0.42.zip"
}
$archive = Join-Path $env:TEMP "$name.zip"
New-Item -ItemType Directory -Force $Destination | Out-Null
Write-Host "Скачивание $downloadUrl"
Write-Host "Модель: $name"
if ($Small) {
    Write-Host "Размер около 45 МБ."
} else {
    Write-Host "Размер около 3.4 ГБ; загрузка и распаковка могут занять время."
}
curl.exe -L --fail --retry 3 --connect-timeout 30 -o $archive $downloadUrl
if ($LASTEXITCODE -ne 0) { throw "Не удалось скачать модель" }
Write-Host "Распаковка..."
Expand-Archive -Path $archive -DestinationPath $Destination -Force
$extracted = Join-Path $Destination $name
if (-not (Test-Path (Join-Path $extracted "conf"))) {
    throw "Модель распакована не туда. Проверьте $Destination"
}
Remove-Item $archive -Force -ErrorAction SilentlyContinue
Write-Host "Готово: $extracted" -ForegroundColor Green
