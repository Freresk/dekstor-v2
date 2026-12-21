@echo off
setlocal
rem Use a clean per-user TEMP outside the workspace.  The workspace carries
rem inherited ACLs (deny delete-child from the DSH sandbox) that break Word:
rem "не удалось создать рабочий файл. Проверьте переменную среды TEMP."
set "TEMP=%USERPROFILE%\DekstorV3Test\temp"
set "TMP=%USERPROFILE%\DekstorV3Test\temp"
if not exist "%TEMP%" mkdir "%TEMP%"
start "" "%~dp0DekstorV3Test.exe"
endlocal
