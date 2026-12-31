@echo off
cd /d "%~dp0"
where py >nul 2>nul
if not errorlevel 1 (
  py -3 server.py --open
  goto done
)
where python >nul 2>nul
if not errorlevel 1 (
  python server.py --open
  goto done
)
echo Python 3.9+ required. Install from https://www.python.org/downloads/
:done
pause
