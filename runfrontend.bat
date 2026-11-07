@echo off
setlocal
cd /d "%~dp0"
docker compose up -d --build --wait --wait-timeout 180
if errorlevel 1 (
    echo Could not start Dream. Check Docker Desktop and run docker compose logs.
    exit /b 1
)
echo Dream is ready. Open the web port ^(default: http://localhost:8386^).
echo Stop: docker compose stop
endlocal
