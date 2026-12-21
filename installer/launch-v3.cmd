@echo off
setlocal
set "TEMP=%~dp0data\temp"
set "TMP=%~dp0data\temp"
if not exist "%TEMP%" mkdir "%TEMP%"
start "" "%~dp0DekstorV3Test.exe"
endlocal
