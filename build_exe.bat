@echo off
setlocal
cd /d "%~dp0"
python build_exe.py
if errorlevel 1 (
  echo.
  echo Build failed.
  exit /b 1
)
echo.
echo Build done: dist\FunctionMouse\FunctionMouse.exe
