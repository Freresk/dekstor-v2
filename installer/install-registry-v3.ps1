param(
    [Parameter(Mandatory = $true)][string]$AppPath
)

$ErrorActionPreference = 'SilentlyContinue'
$key = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\DekstorV3Test'
New-Item -Path $key -Force | Out-Null
Set-ItemProperty -Path $key -Name DisplayName -Value 'Dekstor V3 Test' -Type String
Set-ItemProperty -Path $key -Name DisplayVersion -Value '3.0.0-alpha.20' -Type String
Set-ItemProperty -Path $key -Name Publisher -Value 'Dekstor' -Type String
Set-ItemProperty -Path $key -Name InstallLocation -Value $AppPath -Type String
Set-ItemProperty -Path $key -Name DisplayIcon -Value (Join-Path $AppPath 'DekstorV3Test.exe') -Type String
$uninstall = 'powershell.exe -NoProfile -ExecutionPolicy Bypass -File "' + (Join-Path $AppPath 'uninstall-v3.ps1') + '"'
Set-ItemProperty -Path $key -Name UninstallString -Value $uninstall -Type String
Set-ItemProperty -Path $key -Name QuietUninstallString -Value $uninstall -Type String
Set-ItemProperty -Path $key -Name NoModify -Value 1 -Type DWord
Set-ItemProperty -Path $key -Name NoRepair -Value 1 -Type DWord
