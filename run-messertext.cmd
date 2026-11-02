@echo off
REM Start MesserText from the source tree without leaving a console window.
REM First run creates .venv with "uv sync". Arguments are passed through, e.g. --vault D:\x.messer
REM
REM .venv\Scripts\pythonw.exe and .venv\Scripts\messertext.exe made by uv 0.11 are console launchers
REM and open a console window. So the base interpreter's pythonw.exe (sys.base_prefix of the .venv)
REM runs scripts\messertext-launch.py, which loads the .venv packages and src.
REM Keep this file ASCII only: cmd.exe reads .cmd files as cp932 and breaks on UTF-8 Japanese.
setlocal
cd /d "%~dp0"
set "VPY=.venv\Scripts\python.exe"

if exist "%VPY%" goto :find
where uv >nul 2>nul
if errorlevel 1 (
  echo uv is not installed. See https://docs.astral.sh/uv/ and run this file again.
  pause
  exit /b 1
)
echo Setting up .venv with uv sync ...
uv sync
if errorlevel 1 (
  echo uv sync failed.
  pause
  exit /b 1
)

:find
set "PYW="
for /f "delims=" %%p in ('call "%VPY%" -c "import os,sys;print(os.path.join(sys.base_prefix,'pythonw.exe'))"') do set "PYW=%%p"
if not defined PYW goto :nopyw
if not exist "%PYW%" goto :nopyw
start "" "%PYW%" "%~dp0scripts\messertext-launch.py" %*
exit /b 0

:nopyw
echo pythonw.exe of the base Python was not found. Run: uv sync --reinstall
pause
exit /b 1
