@echo off
setlocal
rem TEMP in the install folder: proven to work for the user-launched V3
rem (alpha.7-alpha.10).  PyInstaller extracts here; Office also uses it.
set "TEMP=%~dp0data\temp"
set "TMP=%~dp0data\temp"
if not exist "%TEMP%" mkdir "%TEMP%"
start "" "%~dp0DekstorV3Test.exe"
endlocal
