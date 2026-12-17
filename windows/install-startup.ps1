# Starts Kota USB at Windows sign-in, without a window, and starts it now.
# Undo: run with -Remove, or delete "Kota USB.lnk" from shell:startup.
param([switch]$Remove)
$root = Split-Path $PSScriptRoot -Parent
$link = Join-Path ([Environment]::GetFolderPath('Startup')) 'Kota USB.lnk'

# Only one copy can hold the serial port.
Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='pythonw.exe'" |
    Where-Object { $_.CommandLine -match 'kota_usb\.py' } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force }

if ($Remove) {
    Remove-Item $link -ErrorAction SilentlyContinue
    Write-Host 'Removed from startup and stopped.'
    return
}

$pythonw = Join-Path $root '.venv\Scripts\pythonw.exe'
if (-not (Test-Path $pythonw)) { throw 'Run windows\setup.ps1 first.' }
$shell = New-Object -ComObject WScript.Shell
$s = $shell.CreateShortcut($link)
$s.TargetPath = $pythonw
$s.Arguments = '-u "' + (Join-Path $root 'host\kota_usb.py') + '" --log "' + (Join-Path $root 'kota_usb.log') + '"'
$s.WorkingDirectory = $root
$s.Description = 'Kota USB: Claude usage to Flipper Zero'
$s.Save()
Start-Sleep -Seconds 1
Start-Process -FilePath $s.TargetPath -ArgumentList $s.Arguments -WorkingDirectory $root
Write-Host "Starts at sign-in ($link). Running now; log: kota_usb.log"
