# Stop DungeonOS from Windows: stop the engine and let Ubuntu sleep again.
#   powershell -ExecutionPolicy Bypass -File Stop-DungeonOS.ps1 [-Distro Ubuntu-24.04] [-InstallHome '~/dungeonos']
param([string]$Distro = 'Ubuntu-24.04', [string]$InstallHome = '~/dungeonos')
wsl.exe -d $Distro -- bash -lc "$InstallHome/dungeonos stop"
Get-CimInstance Win32_Process -Filter "Name='wsl.exe'" |
    Where-Object { $_.CommandLine -like "*-d $Distro*dungeonos-keep-awake*" } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
