@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title Setup - Local Image Gallery

set "VENV=.venv"
set "PYTHON=%VENV%\Scripts\python.exe"
set "REQ=requirements.txt"

echo ==========================================
echo  Local Image Gallery - Setup with uv
echo ==========================================
echo.

if not exist "%REQ%" (
  echo [ERROR] requirements.txt not found in %CD%
  pause
  exit /b 1
)

where uv >nul 2>nul
if errorlevel 1 (
  echo [1/5] uv not found, installing uv...
  powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://astral.sh/uv/install.ps1 | iex"
  set "PATH=%USERPROFILE%\.local\bin;%USERPROFILE%\.cargo\bin;%PATH%"
)
where uv >nul 2>nul
if errorlevel 1 (
  echo.
  echo [ERROR] uv is still not available.
  echo Install it manually: https://docs.astral.sh/uv/getting-started/installation/
  echo Then reopen this window and run setup.bat again.
  pause
  exit /b 1
)

echo [2/5] Ensuring Python 3.12 is available...
uv python install 3.12
if errorlevel 1 (
  echo.
  echo [ERROR] Could not install Python 3.12 via uv.
  echo Install Python 3.12 manually and run this script again.
  pause
  exit /b 1
)

if exist "%VENV%" if not exist "%PYTHON%" (
  echo Found incomplete .venv, removing it...
  rmdir /s /q "%VENV%"
)

if exist "%PYTHON%" (
  echo.
  echo Existing virtual environment found: %CD%\%VENV%
  choice /c YN /n /m "Recreate it cleanly? [Y=clean rebuild, N=reuse] "
  if errorlevel 2 goto :install
  echo Removing old .venv ...
  rmdir /s /q "%VENV%"
)

echo.
echo [3/5] Creating .venv with Python 3.12...
uv venv --python 3.12 "%VENV%"
if errorlevel 1 goto :fail

:install
echo.
echo [4/5] Installing dependencies...
uv pip install --python "%PYTHON%" -r "%REQ%"
if errorlevel 1 (
  echo.
  echo Install failed, retrying with Tsinghua PyPI mirror...
  uv pip install --python "%PYTHON%" --index-url https://pypi.tuna.tsinghua.edu.cn/simple -r "%REQ%"
)
if errorlevel 1 goto :fail

echo.
echo [5/5] Verifying imports...
"%PYTHON%" -c "import fastapi, uvicorn, PIL, onnxruntime, tokenizers; print('imports ok')"
if errorlevel 1 goto :fail
uv pip check --python "%PYTHON%" 2>nul

echo.
echo ==========================================
echo  Setup complete.
echo  Python: %CD%\%PYTHON%
echo  Start : double-click start.bat
echo          http://127.0.0.1:8000/vue/
echo ==========================================
pause
exit /b 0

:fail
echo.
echo [ERROR] Setup failed. Read the messages above.
echo Tips:
echo   - Check network access to PyPI / Tsinghua mirror
echo   - Python must be 3.12 (3.13 may lack wheels)
echo   - onnxruntime is pinned to 1.19.2 on purpose
pause
exit /b 1
