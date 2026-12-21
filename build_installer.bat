@echo off
REM Compiles installer.iss into installer_output\LiveDesk Setup v<version>.exe
REM (version comes from installer.iss's "#define MyAppVersion" - bump it there
REM together with theme.APP_VERSION on each release).
REM Requires Inno Setup: https://jrsoftware.org/isdl.php (free)
cd /d "%~dp0"

for /f "tokens=3 delims= " %%v in ('findstr /b /c:"#define MyAppVersion" installer.iss') do set APPVER=%%v
set APPVER=%APPVER:"=%

if not exist "dist\LiveDesk\LiveDesk.exe" (
    echo dist\LiveDesk\LiveDesk.exe not found. Run build_exe.bat first.
    pause
    exit /b 1
)

set ISCC="C:\Program Files\Inno Setup 7\ISCC.exe"
if not exist %ISCC% set ISCC="C:\Program Files (x86)\Inno Setup 7\ISCC.exe"
if not exist %ISCC% set ISCC="C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
if not exist %ISCC% set ISCC="C:\Program Files\Inno Setup 6\ISCC.exe"
if not exist %ISCC% (
    echo Inno Setup was not found. Install it from https://jrsoftware.org/isdl.php
    echo ^(or open installer.iss in the Inno Setup Compiler and click Build^).
    pause
    exit /b 1
)

%ISCC% installer.iss
echo.
echo Installer built: installer_output\LiveDesk Setup v%APPVER%.exe
pause
