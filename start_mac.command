#!/bin/bash
# Mac (and Linux): start Trackwise on this computer. Press Ctrl+C to stop it.
cd "$(dirname "$0")" || exit 1
if [ ! -x venv/bin/python ]; then
    echo "[ERROR] Run connect_supabase.command first."
    exit 1
fi
DEBUG=True USE_SQLITE=False venv/bin/python manage.py migrate --noinput || exit 1
(sleep 3; open http://127.0.0.1:8000/ 2>/dev/null) &
echo "Starting at http://127.0.0.1:8000/  (press Ctrl+C to stop)"
DEBUG=True USE_SQLITE=False venv/bin/python manage.py runserver 127.0.0.1:8000
