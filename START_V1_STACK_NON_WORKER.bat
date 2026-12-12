@echo off
setlocal

REM Starts the control plane (NATS + backend + web) WITHOUT the worker.
REM Used when the worker runs on another machine, which is why NATS listens on all interfaces.
set "ROOT=%~dp0"
if "%ROOT:~-1%"=="\" set "ROOT=%ROOT:~0,-1%"

set "SERVER1_DIR=%ROOT%\Server1"
set "NATS_DIR=%SERVER1_DIR%\nats"
set "WEB_DIR=%SERVER1_DIR%\frontend\web"

if not exist "%NATS_DIR%\data" mkdir "%NATS_DIR%\data"

REM nats-server is looked up on PATH first; otherwise Server1\nats\nats-server.exe is used.
REM The full path is resolved because cmd cannot find a quoted program name without a path.
set "NATS_BIN="
for /f "delims=" %%i in ('where nats-server 2^>nul') do if not defined NATS_BIN set "NATS_BIN=%%i"
if not defined NATS_BIN if exist "%NATS_DIR%\nats-server.exe" set "NATS_BIN=%NATS_DIR%\nats-server.exe"
if not defined NATS_BIN goto :nats_missing

echo [Subutai] Starting: NATS (JetStream), Server1 backend, Web

start "Subutai-NATS" /D "%SERVER1_DIR%" cmd /k ""%NATS_BIN%" -js -sd "%NATS_DIR%\data" -a 0.0.0.0 -m 8222"
timeout /t 2 >nul

REM The backend imports the services/ package at the repository root, so PYTHONPATH is set.
set "PYTHONPATH=%ROOT%;%SERVER1_DIR%"
start "Subutai-Server1" /D "%SERVER1_DIR%" cmd /k uvicorn backend.app.main:app --reload --port 8000
timeout /t 2 >nul

start "Subutai-Web" /D "%WEB_DIR%" cmd /k npm run dev

echo [Subutai] 3 services started.
endlocal
exit /b 0

:nats_missing
echo [ERROR] nats-server not found. Add it to PATH or place it at "%NATS_DIR%\nats-server.exe".
endlocal
exit /b 1
