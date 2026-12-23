@echo off
setlocal
cd /d "%~dp0"
title Trackwise - Connect to Supabase
echo ==============================================================================
echo       Trackwise - connect to your Supabase database (steps: SUPABASE.md)
echo ==============================================================================
echo.
where python >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Python was not found. Install Python 3.12 or 3.13 from https://www.python.org/downloads/
    echo         Tick "Add Python to PATH" during installation, then run this file again.
    goto :fail
)

echo [1/5] Installing packages (a few minutes the first time)...
if not exist "venv" python -m venv venv
if errorlevel 1 goto :fail
call venv\Scripts\activate.bat
pip install -q -r requirements.txt
if errorlevel 1 goto :fail

echo [2/5] Preparing the settings file...
set "EXPORT="
if exist "trackwise-export-supabase.zip" set "EXPORT=trackwise-export-supabase.zip"
python deploy\prepare_env.py
if errorlevel 3 goto :paste
if errorlevel 1 goto :fail
if not exist "db.sqlite3" goto :paste
echo.
echo This PC already has a Trackwise database (db.sqlite3).
set "MOVE=Y"
set /p MOVE=Copy its clients, invoices and staff accounts to Supabase? [Y/n]:
if /I "%MOVE%"=="n" goto :paste
set "EXPORT=trackwise-export-supabase.zip"
python manage.py migrate --noinput
if errorlevel 1 goto :fail
python manage.py export_for_server --output "%EXPORT%"
if errorlevel 1 goto :fail

:paste
echo.
echo [3/5] Notepad is opening. Paste your four Supabase values at the top, save (Ctrl+S) and close it.
start "" /wait notepad.exe .env

echo [4/5] Testing the connection...
python manage.py check_database
if errorlevel 1 (
    echo.
    pause
    goto :paste
)

echo [5/5] Creating the tables in Supabase (this can take a few minutes)...
python manage.py migrate --noinput
if errorlevel 1 goto :fail
if defined EXPORT (
    python manage.py import_from_export "%EXPORT%" --yes
    if errorlevel 1 goto :fail
    move /y "%EXPORT%" "trackwise-export-supabase-done.zip" >nul
    echo.
    echo Your data was copied. trackwise-export-supabase-done.zip is confidential: delete it once you have checked the app.
)
python manage.py upload_documents
if errorlevel 1 goto :fail
echo.
echo Supabase is connected. Finishing the normal set-up. Answer N to demonstration data.
call install_windows.bat
exit /b

:fail
echo.
echo [ERROR] Stopped. Read the message above, fix it, and run this file again.
pause
exit /b 1
