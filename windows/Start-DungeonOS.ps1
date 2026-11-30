# Start DungeonOS from Windows: hold Ubuntu awake, start the engine, open the console.
#   powershell -ExecutionPolicy Bypass -File Start-DungeonOS.ps1 [-Distro Ubuntu-24.04] [-InstallHome '~/dungeonos']
param([string]$Distro = 'Ubuntu-24.04', [string]$InstallHome = '~/dungeonos')
$hold = Get-CimInstance Win32_Process -Filter "Name='wsl.exe'" | Where-Object { $_.CommandLine -like "*-d $Distro*dungeonos-keep-awake*" }
if (-not $hold) {
    Start-Process -WindowStyle Hidden wsl.exe -ArgumentList '-d', $Distro, '--exec', 'bash', '-c', 'exec -a dungeonos-keep-awake sleep infinity'
}
wsl.exe -d $Distro -- bash -lc "$InstallHome/dungeonos start"
$port = (wsl.exe -d $Distro -- bash -lc "grep -o '\`"port\`": *[0-9]*' $InstallHome/settings.json | grep -o '[0-9]*'").Trim()
if ($port) { Start-Process "http://localhost:$port" }
