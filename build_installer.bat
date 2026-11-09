@echo off
setlocal
cd /d "%~dp0"
python build_installer.py %*
if errorlevel 1 (
  echo.
  echo Build failed.
  exit /b 1
)
echo.
echo Build done: dist\installer\
