@echo off
REM Build dist\MesserText\MesserText.exe (PyInstaller onedir, no console window).
REM Onedir keeps the Qt DLLs replaceable (LGPL). Notes and settings live in %APPDATA%\MesserText,
REM not in dist\, so rebuilding never touches user data.
REM Steps: write the build time and commit (shown in Help > Version), bundle with the icon,
REM then add the license files and zip it for a release.
REM Keep this file ASCII only: cmd.exe reads .cmd files as cp932 and breaks on UTF-8 Japanese.
setlocal
cd /d "%~dp0.."

uv run python scripts\write_build_info.py
if errorlevel 1 goto :fail

uv run --group build pyinstaller --noconfirm --clean --onedir --windowed ^
  --name MesserText --distpath dist --workpath build\pyinstaller --specpath build ^
  --icon "%CD%\src\messertext\assets\messertext.ico" ^
  --add-data "%CD%\src\messertext\assets;messertext\assets" ^
  "%CD%\scripts\exe_entry.py"
if errorlevel 1 goto :fail

REM Add the licenses (MIT, LGPL for Qt/PySide6, ...) and make dist\MesserText-<version>-win64.zip
uv run python scripts\collect_licenses.py
if errorlevel 1 goto :fail
echo.
echo built: dist\MesserText\MesserText.exe
exit /b 0

:fail
echo.
echo build failed.
exit /b 1
