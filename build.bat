@echo off
:: SoftiCoder — Windows one-click build
:: Double-click this file or run from terminal: build.bat [args]
::
:: Examples:
::   build.bat              full build
::   build.bat --py-only    only PyInstaller
::   build.bat --el-only    only electron-builder
::   build.bat --clean      wipe build artifacts
::   build.bat --dev        npm install only (no packaging)

title SoftiCoder Build
setlocal

set PYTHON_EXE=

:: 1. Try "python" — but make sure it is not the Windows Store stub.
::    The stub lives in windowsapps\ and cannot create a process normally.
for /f "delims=" %%P in ('where python 2^>nul') do (
    echo %%P | findstr /i "windowsapps" >nul
    if errorlevel 1 (
        :: Not a Store stub — verify it actually runs
        "%%P" -c "import sys" >nul 2>&1
        if not errorlevel 1 (
            set PYTHON_EXE=%%P
            goto :found
        )
    )
)

:: 2. Try "py" launcher (skips Store stub automatically when -3 flag is used)
py -3 -c "import sys" >nul 2>&1
if not errorlevel 1 (
    set PYTHON_EXE=py -3
    goto :found
)

:: 3. Try common install paths
for %%D in (
    "C:\Program Files\Python313"
    "C:\Program Files\Python312"
    "C:\Program Files\Python311"
    "C:\Program Files\Python310"
    "C:\Program Files\Python39"
    "C:\Program Files\Python38"
    "%LOCALAPPDATA%\Programs\Python\Python313"
    "%LOCALAPPDATA%\Programs\Python\Python312"
    "%LOCALAPPDATA%\Programs\Python\Python311"
    "%LOCALAPPDATA%\Programs\Python\Python310"
    "%LOCALAPPDATA%\Programs\Python\Python39"
) do (
    if exist "%%~D\python.exe" (
        set PYTHON_EXE=%%~D\python.exe
        goto :found
    )
)

echo ERROR: Python 3.8+ not found.
echo Install Python from https://python.org and make sure to check "Add to PATH".
pause
exit /b 1

:found
echo Using Python: %PYTHON_EXE%
%PYTHON_EXE% build.py %*

if %errorlevel%==0 (
    echo.
    echo Build finished. Check the dist\ folder.
) else (
    echo.
    echo Build FAILED. See errors above.
)
pause
endlocal
