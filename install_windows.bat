@echo off
setlocal
title Trackwise Tax Consultant UAE - Windows Installer
color 0B
echo ==============================================================================
echo       Trackwise Tax Consultant UAE - Windows set-up (version 2)
echo ==============================================================================
echo.

where python >nul 2>nul
if %errorlevel% neq 0 (
    color 0C
    echo [ERROR] Python was not found. Install Python 3.12 or 3.13 from https://www.python.org/downloads/
    echo         Tick "Add Python to PATH" during installation, then run this file again.
    pause
    exit /b 1
)
python -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)"
if %errorlevel% neq 0 (
    color 0C
    echo [ERROR] Python 3.11 or newer is required.
    pause
    exit /b 1
)
echo [1/6] Python found.

if not exist "venv" (
    echo [2/6] Creating virtual environment...
    python -m venv venv || goto :fail
) else (
    echo [2/6] Virtual environment already exists.
)
call venv\Scripts\activate.bat

echo [3/6] Installing packages...
python -m pip install --upgrade pip >nul
pip install -r requirements.txt || goto :fail

echo [4/6] Preparing configuration (.env)...
if not exist ".env" (
    copy .env.example .env >nul
    python -c "import secrets,re,pathlib; p=pathlib.Path('.env'); t=p.read_text(); p.write_text(re.sub(r'^SECRET_KEY=.*$', 'SECRET_KEY='+secrets.token_urlsafe(64), t, flags=re.M))"
    echo Created .env with a new random SECRET_KEY. Fill in your firm details in .env before printing invoices.
) else (
    echo .env already exists - left unchanged.
)

echo [5/6] Creating / upgrading the database...
python manage.py migrate --noinput || goto :fail
python manage.py populate_history --auto >nul 2>&1

echo [6/6] Administrator account...
python -c "import os,django; os.environ.setdefault('DJANGO_SETTINGS_MODULE','config.settings'); django.setup(); from django.contrib.auth import get_user_model as g; raise SystemExit(0 if g().objects.filter(is_superuser=True).exists() else 1)"
if %errorlevel% neq 0 (
    echo No administrator yet. Choose a username, email and a strong password ^(12+ characters^).
    python manage.py createsuperuser || goto :fail
) else (
    echo An administrator already exists - passwords are never reset by this installer.
)

echo.
set /p DEMO=Load demonstration data (3 sample clients)? [y/N]:
if /I "%DEMO%"=="y" python manage.py seed_uae_data

echo.
echo ==============================================================================
echo   Set-up complete. Double-click start_windows.bat to run the app.
echo   At first sign-in, administrators and partners set up an authenticator app
echo   (Microsoft Authenticator, Google Authenticator, 1Password, ...).
echo ==============================================================================
pause
exit /b 0

:fail
color 0C
echo.
echo [ERROR] Set-up stopped. Read the message above, fix it, and run this file again.
pause
exit /b 1
