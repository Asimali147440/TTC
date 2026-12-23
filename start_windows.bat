@echo off
title Trackwise Tax Consultant UAE - Server
color 0A
if not exist "venv" (
    color 0C
    echo [ERROR] Run install_windows.bat first.
    pause
    exit /b 1
)
call venv\Scripts\activate.bat
python manage.py migrate --noinput
python manage.py populate_history --auto >nul 2>&1
echo Starting at http://127.0.0.1:8000/  (press Ctrl+C to stop)
start "" /b cmd /c "timeout /t 3 /nobreak >nul & start http://127.0.0.1:8000/"
python manage.py runserver 127.0.0.1:8000
pause
