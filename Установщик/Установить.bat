@echo off
chcp 65001 >nul
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1"
if errorlevel 1 (
  echo.
  echo Установка не завершилась.
) else (
  echo.
  echo Установка завершена. Ярлык «Помощник» на рабочем столе.
)
pause
