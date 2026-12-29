@echo off
rem Double-click this file to find today's jobs.
cd /d "%~dp0"
set "PY=py -3"
%PY% -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>&1
if not errorlevel 1 goto run
set "PY=python"
%PY% -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>&1
if not errorlevel 1 goto run
echo Python 3.11 or newer is needed.
echo Get it from https://www.python.org/downloads/ and then double-click this file again.
pause
exit /b 1
:run
%PY% -m jobfinder %*
echo.
pause
