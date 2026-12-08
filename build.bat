@echo off
echo ============================================
echo  UK Repeater Exporter - EXE Builder
echo ============================================
echo.

:: Change to the folder where this batch file lives
cd /d "%~dp0"
echo Working directory: %CD%
echo.

python --version >nul 2>&1
if errorlevel 1 (
    echo ERROR: Python not found.
    pause
    exit /b 1
)

echo Installing dependencies...
python -m pip install requests pyinstaller --quiet

echo.
echo Building exe...
python -m PyInstaller --onefile --windowed --name "UKRepeaterExporter" "%~dp0uk_repeater_exporter.py"

echo.
if exist "%~dp0dist\UKRepeaterExporter.exe" (
    echo ============================================
    echo  SUCCESS! Your exe is at:
    echo  %~dp0dist\UKRepeaterExporter.exe
    echo ============================================
    explorer "%~dp0dist"
) else (
    echo BUILD FAILED - check output above for errors
)
pause
