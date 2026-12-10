$ErrorActionPreference = "Stop"
$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
$Source = Join-Path $Here "app"
$Dest = Join-Path $env:LOCALAPPDATA "WollyAssistant"

function Find-Python {
    $candidates = @()
    $py = Get-Command py -ErrorAction SilentlyContinue
    if ($py) { $candidates += $py.Source }
    $python = Get-Command python -ErrorAction SilentlyContinue
    if ($python) { $candidates += $python.Source }
    $candidates += Get-ChildItem -Path "$env:LOCALAPPDATA\Programs\Python" -Filter python.exe -Recurse -ErrorAction SilentlyContinue |
        Select-Object -ExpandProperty FullName
    foreach ($path in $candidates) {
        if (-not $path) { continue }
        if ($path -like "*\WindowsApps\*") { continue }
        if ($path -like "*\py.exe") {
            $exe = & py -3 -c "import sys; print(sys.executable)" 2>$null | Select-Object -Last 1
            if ($LASTEXITCODE -eq 0 -and $exe) { return $exe.Trim() }
            continue
        }
        & $path -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 9) else 1)" 2>$null
        if ($LASTEXITCODE -eq 0) { return $path }
    }
    return $null
}

Write-Host "Проверяю Python..."
$python = Find-Python
if (-not $python) {
    Write-Host "Python не найден. Устанавливаю Python 3.12..."
    $winget = Get-Command winget -ErrorAction SilentlyContinue
    if (-not $winget) {
        throw "Нет winget. Установите Python 3.12 с python.org и запустите установщик ещё раз."
    }
    & winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements
    $env:Path = [Environment]::GetEnvironmentVariable("Path", "User") + ";" + [Environment]::GetEnvironmentVariable("Path", "Machine")
    $python = Find-Python
}
if (-not $python) {
    throw "Python установлен, но не находится. Закройте окно и запустите установщик ещё раз."
}

Write-Host "Устанавливаю библиотеки..."
& $python -m pip install --user pillow tzdata

Write-Host "Копирую Помощник Wolly..."
New-Item -ItemType Directory -Force -Path $Dest | Out-Null
Copy-Item -Path (Join-Path $Source "*") -Destination $Dest -Recurse -Force
Copy-Item -Path (Join-Path $Source "config.json") -Destination (Join-Path $Dest "config.json") -Force

$pathFile = Join-Path $Dest "_python_path.txt"
& $python -c "import sys; from pathlib import Path; Path(r'$pathFile').write_text(sys.executable, encoding='utf-8')"
$pythonExe = (Get-Content -Raw -Encoding UTF8 $pathFile).Trim()
Remove-Item $pathFile
$pythonw = Join-Path (Split-Path $pythonExe) "pythonw.exe"
if (-not (Test-Path $pythonw)) { $pythonw = $pythonExe }

$desktop = [Environment]::GetFolderPath("Desktop")
$shortcutPath = Join-Path $desktop "Помощник Wolly.lnk"
$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($shortcutPath)
$shortcut.TargetPath = $pythonw
$shortcut.Arguments = "`"$Dest\app.py`""
$shortcut.WorkingDirectory = $Dest
$shortcut.IconLocation = "$Dest\wolly.ico,0"
$shortcut.Description = "Помощник Wolly"
$shortcut.Save()

Write-Host "Готово. Ярлык на рабочем столе: $shortcutPath"
Start-Process -FilePath $pythonw -ArgumentList "`"$Dest\app.py`"" -WorkingDirectory $Dest
