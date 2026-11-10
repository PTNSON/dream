@echo off
setlocal
cd /d "%~dp0"
where docker >nul 2>&1
if errorlevel 1 goto wsl
if "%~1"=="--status" (docker compose ps & exit /b)
if "%~1"=="--logs" (docker compose logs --follow --tail=100 api web & exit /b)
if "%~1"=="--stop" (docker compose stop & exit /b)
if "%~1"=="--verify" goto verify
if "%~1"=="--verify-browser" goto verifybrowser
if "%~1"=="--build" goto build
if not "%~1"=="" goto usage
docker compose up -d --wait --wait-timeout 180
goto result
:build
docker compose up -d --build --wait --wait-timeout 180
:result
if errorlevel 1 (
    echo Could not start Dream. Check Docker Desktop and run docker compose logs.
    exit /b 1
)
echo Dream is ready. Open the web port ^(default: http://localhost:8386^).
echo Stop: docker compose stop
exit /b 0
:verify
docker compose --profile verify run --build --rm verify
goto verifyresult
:verifybrowser
docker compose --profile verify run --build --rm verify --browser
:verifyresult
set "VERIFY_RESULT=%errorlevel%"
docker compose --profile verify stop verify-db
docker compose --profile verify rm -f verify-db
exit /b %VERIFY_RESULT%
:wsl
rem Prefer Docker Desktop; support an existing Docker Engine inside WSL as well.
where wsl >nul 2>&1
if errorlevel 1 (
    echo Docker is unavailable. Start Docker Desktop or install Docker Engine with Compose in WSL.
    exit /b 1
)
if not "%~1"=="" if not "%~1"=="--build" if not "%~1"=="--status" if not "%~1"=="--logs" if not "%~1"=="--stop" if not "%~1"=="--verify" if not "%~1"=="--verify-browser" goto usage
rem A relative path avoids passing Windows paths through shell string interpolation.
wsl --exec bash ./runfrontend.sh %1
exit /b %errorlevel%
:usage
echo Usage: runfrontend.bat [--build^|--status^|--logs^|--stop^|--verify^|--verify-browser]
exit /b 2
endlocal
