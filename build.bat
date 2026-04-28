@echo off
:: AI IDE — Windows one-click build
:: Double-click this file or run from terminal: build.bat [args]
::
:: Examples:
::   build.bat              full build
::   build.bat --py-only    only PyInstaller
::   build.bat --el-only    only electron-builder
::   build.bat --clean      wipe build artifacts
::   build.bat --dev        npm install only (no packaging)

title AI IDE Build

:: Try py launcher first (Windows), then plain python
where py >nul 2>&1
if %errorlevel%==0 (
    py build.py %*
) else (
    where python >nul 2>&1
    if %errorlevel%==0 (
        python build.py %*
    ) else (
        echo ERROR: Python not found. Install Python 3.8+ and ensure it is on PATH.
        pause
        exit /b 1
    )
)

if %errorlevel%==0 (
    echo.
    echo Build finished. Check the dist\ folder.
) else (
    echo.
    echo Build FAILED. See errors above.
)
pause
