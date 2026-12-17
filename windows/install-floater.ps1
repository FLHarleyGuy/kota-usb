# Adds the usage floater to Windows sign-in and the Desktop, and starts it now.
# Undo: run with -Remove.
param([switch]$Remove)
$root = Split-Path $PSScriptRoot -Parent
$startup = Join-Path ([Environment]::GetFolderPath('Startup')) 'Usage Floater.lnk'
$desktop = Join-Path ([Environment]::GetFolderPath('Desktop')) 'Usage Floater.lnk'

Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='pythonw.exe'" |
    Where-Object { $_.CommandLine -match 'usage_floater\.py' } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force }

if ($Remove) {
    Remove-Item $startup, $desktop -ErrorAction SilentlyContinue
    Write-Host 'Floater removed from startup and Desktop, and closed.'
    return
}

$pythonw = Join-Path $root '.venv\Scripts\pythonw.exe'
if (-not (Test-Path $pythonw)) { throw 'Run windows\setup.ps1 first.' }
$shell = New-Object -ComObject WScript.Shell
foreach ($link in $startup, $desktop) {
    $s = $shell.CreateShortcut($link)
    $s.TargetPath = $pythonw
    $s.Arguments = '"' + (Join-Path $root 'host\usage_floater.py') + '"'
    $s.WorkingDirectory = $root
    $s.Description = 'Usage floater: AI tool usage limits on the desktop'
    $s.Save()
}
Start-Process -FilePath $pythonw -ArgumentList ('"' + (Join-Path $root 'host\usage_floater.py') + '"') -WorkingDirectory $root
Write-Host 'Floater running; starts at sign-in. Right-click it for options.'
