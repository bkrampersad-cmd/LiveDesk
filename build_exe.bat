@echo off
echo ============================================
echo  LiveDesk - Build
echo ============================================
echo.
REM Builds dist\LiveDesk\LiveDesk.exe (onedir - keep the whole "LiveDesk"
REM folder together). Run this ON WINDOWS. Next step: build_installer.bat.
cd /d "%~dp0"

python --version >nul 2>&1
IF ERRORLEVEL 1 ( echo ERROR: Python not found. & pause & exit /b 1 )

IF NOT EXIST icon.ico (
    echo WARNING: icon.ico not found - run "python gen_icon.py" to rebuild it from logo.svg.
    echo.
)
IF NOT EXIST "User Manual.pdf" (
    echo WARNING: "User Manual.pdf" not found - run "python generate_manual.py" first
    echo          if you want it bundled.
    echo.
)

if not exist "venv\Scripts\activate.bat" (
    echo Creating virtual environment...
    python -m venv venv
    if errorlevel 1 ( echo ERROR: couldn't create the venv. & pause & exit /b 1 )
)
call "venv\Scripts\activate.bat"
echo Using:
where python
echo.

echo [1/2] Updating pip...
python -m pip install --upgrade pip
echo [2/2] Installing/updating dependencies from requirements.txt...
pip install -r requirements.txt
if errorlevel 1 ( echo Dependency install failed - not building. & pause & exit /b 1 )
echo.

echo Cleaning previous build...
rmdir /s /q build 2>nul
rmdir /s /q dist 2>nul

REM Only the Qt modules LiveDesk uses are kept; QtWebEngine and
REM QtMultimedia bring their own resources/plugins via PyInstaller's hooks.
set PDF=
IF EXIST "User Manual.pdf" set PDF=--add-data "User Manual.pdf;."

echo Building LiveDesk.exe...
pyinstaller --noconfirm --onedir --windowed ^
  --name "LiveDesk" ^
  --icon "icon.ico" ^
  --add-data "icon.ico;." ^
  --add-data "logo.png;." ^
  --add-data "samples;samples" ^
  %PDF% ^
  --hidden-import PySide6.QtWebEngineWidgets ^
  --hidden-import PySide6.QtWebEngineCore ^
  --hidden-import PySide6.QtMultimedia ^
  --hidden-import PySide6.QtMultimediaWidgets ^
  --hidden-import psutil ^
  --collect-all soundcard ^
  --collect-submodules winrt ^
  --hidden-import winrt.windows.media.control ^
  --hidden-import winrt.windows.storage.streams ^
  --hidden-import winrt.windows.foundation ^
  --hidden-import winrt.windows.foundation.collections ^
  --exclude-module PySide6.Qt3DCore ^
  --exclude-module PySide6.QtCharts ^
  --exclude-module PySide6.QtDataVisualization ^
  --exclude-module PySide6.QtQuick3D ^
  --exclude-module PySide6.QtPdf ^
  --exclude-module PySide6.QtDesigner ^
  --exclude-module PySide6.QtBluetooth ^
  --exclude-module PySide6.QtSensors ^
  --exclude-module PySide6.QtSerialPort ^
  --exclude-module PySide6.QtTest ^
  main.py
IF ERRORLEVEL 1 ( echo Build failed. & pause & exit /b 1 )

echo.
echo ============================================
echo  Done!  dist\LiveDesk\LiveDesk.exe
echo ============================================
echo Settings and the wallpaper library live in %%LOCALAPPDATA%%\LiveDesk.
echo Next: run build_installer.bat to create a Setup.exe you can hand out.
pause
