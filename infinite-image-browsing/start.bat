@echo off
setlocal
cd /d "%~dp0"
title Local Image Gallery

set "PYTHON=.venv\Scripts\python.exe"
if not exist "%PYTHON%" set "PYTHON=python"

rem If the server is already listening on 8000, just open the UI.
netstat -ano | findstr :8000 | findstr LISTENING >nul
if not errorlevel 1 (
  echo Server already running on port 8000, opening browser...
  start "" powershell -NoProfile -WindowStyle Hidden -Command "Start-Sleep -Milliseconds 500; Start-Process 'http://127.0.0.1:8000/vue/'"
  exit /b 0
)

rem Build the Vue frontend on first run if dist is missing.
if not exist "..\gallery-web\dist\index.html" (
  echo Frontend build not found, running npm build...
  pushd "..\gallery-web"
  call npm run build
  popd
)

echo Starting server: http://127.0.0.1:8000/vue/
start "" powershell -NoProfile -WindowStyle Hidden -Command "Start-Sleep -Seconds 3; Start-Process 'http://127.0.0.1:8000/vue/'"
"%PYTHON%" app.py --port 8000
if errorlevel 1 (
  echo.
  echo Server exited with an error.
  pause
)
endlocal
