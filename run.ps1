#Requires -Version 5.1
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Python = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) {
    throw "Окружение не найдено. Сначала запустите .\setup.ps1"
}
$env:PYTHONPATH = Join-Path $Root "src"
& $Python -m dekstor_v2 @args
exit $LASTEXITCODE
