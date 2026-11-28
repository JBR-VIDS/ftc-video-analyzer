@echo off
REM Builds the Windows app on this PC. Double-click it, or run it from a terminal.
REM Needs: Python 3.11+ and Node.js 22+ installed (tick "Add to PATH" when installing Python).
REM Optional: Inno Setup 6 (https://jrsoftware.org/isinfo.php) to also make a Setup.exe installer.
setlocal
cd /d "%~dp0\.."

echo === 1/4  Building the web UI ===
pushd frontend
call npm ci || goto :fail
call npm run build || goto :fail
popd

echo === 2/4  Installing Python packages ===
if not exist ".venv" python -m venv .venv || goto :fail
call .venv\Scripts\activate.bat || goto :fail
python -m pip install --upgrade pip >nul
pip install -r desktop\requirements-desktop.txt || goto :fail

echo === 3/4  Packaging the app ===
pushd desktop
pyinstaller ftc_analyzer.spec --noconfirm || goto :fail

echo === 4/4  Making the installer ===
set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if exist "%ISCC%" (
  "%ISCC%" /DAppVersion=0.2.0 installer.iss || goto :fail
  echo.
  echo Done. Installer: desktop\Output\FTC-Video-Analyzer-Setup-0.2.0.exe
) else (
  echo Inno Setup not found, so no installer was made.
  echo The app itself is ready: desktop\dist\FTC Video Analyzer\FTC Video Analyzer.exe
)
popd
pause
exit /b 0

:fail
echo.
echo Build failed. Scroll up to see the first error.
pause
exit /b 1
