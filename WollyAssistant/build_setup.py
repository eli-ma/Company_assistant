"""Собирает папку установщика Помощника Wolly без личного вебхука."""

from __future__ import annotations

import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DESKTOP = Path.home() / "Desktop"
SETUP = DESKTOP / "Установщик Wolly"
APP = SETUP / "app"
FONTS = ROOT.parent / "WollyWeb" / "web" / "fonts"
FONT_FILES = (
    FONTS / "LT_wave" / "LTWave-Regular.otf",
    FONTS / "Montserrat" / "Montserrat-Regular.ttf",
    FONTS / "Noto_Serif" / "NotoSerif-Regular.ttf",
)


def main() -> None:
    if SETUP.exists():
        shutil.rmtree(SETUP)
    APP.mkdir(parents=True)
    for name in ("app.py", "autosend_client.py", "bitrix_api.py", "wolly.ico", "wolly.png"):
        shutil.copy2(ROOT / name, APP / name)
    for source in FONT_FILES:
        target = APP / "fonts" / source.parent.name / source.name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
    (APP / "config.json").write_text("{}\n", encoding="utf-8")
    (SETUP / "Установить.bat").write_text(
        "\r\n".join(
            [
                "@echo off",
                "chcp 65001 >nul",
                "cd /d \"%~dp0\"",
                "powershell -NoProfile -ExecutionPolicy Bypass -File \"%~dp0install.ps1\"",
                "if errorlevel 1 (",
                "  echo.",
                "  echo Установка не завершилась.",
                ") else (",
                "  echo.",
                "  echo Установка завершена. Ярлык «Помощник Wolly» на рабочем столе.",
                ")",
                "pause",
                "",
            ]
        ),
        encoding="utf-8",
    )
    (SETUP / "install.ps1").write_text(INSTALL_PS1, encoding="utf-8-sig")
    print(SETUP)


INSTALL_PS1 = r"""$ErrorActionPreference = "Stop"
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
"""


if __name__ == "__main__":
    main()
