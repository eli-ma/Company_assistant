$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root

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
        if ($path -like "*\py.exe") {
            & py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 9) else 1)" 2>$null
            if ($LASTEXITCODE -eq 0) { return @("py", "-3") }
            continue
        }
        & $path -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 9) else 1)" 2>$null
        if ($LASTEXITCODE -eq 0) { return @($path) }
    }
    return $null
}

Write-Host "Проверяю Python..."
$python = Find-Python
if (-not $python) {
    Write-Host "Python не найден. Устанавливаю Python 3.12..."
    $winget = Get-Command winget -ErrorAction SilentlyContinue
    if (-not $winget) {
        throw "Нет winget. Установите Python 3.12 с python.org и запустите install.bat ещё раз."
    }
    & winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements
    $env:Path = [Environment]::GetEnvironmentVariable("Path", "User") + ";" + [Environment]::GetEnvironmentVariable("Path", "Machine")
    $python = Find-Python
}
if (-not $python) {
    throw "Python установлен, но не находится. Закройте окно и запустите install.bat ещё раз."
}

Write-Host "Устанавливаю библиотеку для предпросмотра картинок..."
& @python -m pip install --user pillow tzdata

$pathFile = Join-Path $Root "_python_path.txt"
if ($python[0] -eq "py") {
    & py -3 -c "import sys; from pathlib import Path; Path(r'$pathFile').write_text(sys.executable, encoding='utf-8')"
} else {
    & $python[0] -c "import sys; from pathlib import Path; Path(r'$pathFile').write_text(sys.executable, encoding='utf-8')"
}
$pythonExe = (Get-Content -Raw -Encoding UTF8 $pathFile).Trim()
Remove-Item $pathFile
$pythonw = Join-Path (Split-Path $pythonExe) "pythonw.exe"
if (-not (Test-Path $pythonw)) { $pythonw = $pythonExe }

$desktop = [Environment]::GetFolderPath("Desktop")
$oldShortcut = Join-Path $desktop "Сообщения в канал.lnk"
if (Test-Path $oldShortcut) { Remove-Item $oldShortcut }
$shortcutPath = Join-Path $desktop "Помощник Wolly.lnk"
$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($shortcutPath)
$shortcut.TargetPath = $pythonw
$shortcut.Arguments = "`"$Root\app.py`""
$shortcut.WorkingDirectory = $Root
$shortcut.IconLocation = "$Root\wolly.ico,0"
$shortcut.Description = "Помощник Wolly: сообщения в канал Битрикс24"
$shortcut.Save()

Write-Host "Ярлык создан: $shortcutPath"
Write-Host "Открываю приложение..."
Start-Process -FilePath $pythonw -ArgumentList "`"$Root\app.py`"" -WorkingDirectory $Root
