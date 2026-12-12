@echo off
setlocal

set "ROOT=%~dp0"
if "%ROOT:~-1%"=="\" set "ROOT=%ROOT:~0,-1%"

pushd "%ROOT%"

docker build -f Server2\worker\Dockerfile.engine -t subutai-engine:latest .
if errorlevel 1 (
  echo [ERROR] Engine image build failed.
  popd
  exit /b 1
)

echo [OK] subutai-engine:latest is ready.
popd
endlocal