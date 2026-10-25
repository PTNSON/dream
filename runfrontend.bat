@echo off
REM One command to launch the Dream web dashboard: DB + API (docker) + frontend (Next.js).
REM Usage:  runfrontend    (from the repo root, in cmd)
REM Stop:   Ctrl+C stops the UI;  "docker compose stop db api"  stops the backend.
setlocal
cd /d "%~dp0"

echo [1/2] Starting DB + API (docker)...
docker compose up -d db api
if errorlevel 1 (
    echo.
    echo ^>^> Could not start docker services. Is Docker Desktop running?
    exit /b 1
)

echo [2/2] Starting web UI at http://localhost:8386  (Ctrl+C to stop)
cd frontend
if not exist node_modules (
    echo Installing frontend deps ^(first run^)...
    call npm install
)
call npm run dev
endlocal
