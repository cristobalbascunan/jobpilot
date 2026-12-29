# Creates the Python environment and a desktop shortcut. Safe to run again after an update.
$ErrorActionPreference = 'Stop'
$backend = Join-Path $PSScriptRoot 'backend'
$venv = Join-Path $backend '.venv'

$python = Get-Command py, python -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $python) { throw 'Python was not found. Install Python 3.13 or later from https://www.python.org/downloads/' }
if (-not (Test-Path (Join-Path $venv 'Scripts\python.exe'))) {
    & $python.Source -c 'import sys; sys.exit(sys.version_info < (3, 13))'
    if ($LASTEXITCODE) { throw 'JobPilot needs Python 3.13 or later: https://www.python.org/downloads/' }
    & $python.Source -m venv $venv
    if ($LASTEXITCODE) { throw 'The Python environment could not be created' }
}
& (Join-Path $venv 'Scripts\python.exe') -m pip install --disable-pip-version-check -r (Join-Path $backend 'requirements.txt')
if ($LASTEXITCODE) { throw 'The packages could not be installed' }

$desktop = if ($env:JOBPILOT_SHORTCUT_FOLDER) { $env:JOBPILOT_SHORTCUT_FOLDER } else { [Environment]::GetFolderPath('Desktop') }
$shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $desktop 'JobPilot.lnk'))
$shortcut.TargetPath = Join-Path $venv 'Scripts\pythonw.exe'
$shortcut.Arguments = '-m app.desktop'
$shortcut.WorkingDirectory = $backend
$shortcut.Save()
Write-Host 'Done. Open JobPilot from your desktop.'
