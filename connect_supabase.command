#!/bin/bash
# Mac (and Linux): set up Trackwise and connect it to Supabase. Steps: SUPABASE.md
cd "$(dirname "$0")" || exit 1

fail() {
    echo
    echo "[ERROR] Stopped. Read the message above, fix it, and run this file again."
    exit 1
}

echo "Trackwise - connect to your Supabase database"
echo
PYTHON=""
for candidate in python3.13 python3.12 python3.11 python3; do
    if "$candidate" -c 'import sys; sys.exit(not ((3, 11) <= sys.version_info[:2] <= (3, 13)))' 2>/dev/null; then
        PYTHON="$candidate"
        break
    fi
done
if [ -z "$PYTHON" ] && [ ! -x venv/bin/python ]; then
    echo "Python 3.11, 3.12 or 3.13 was not found. Install Python 3.13 from https://www.python.org/downloads/"
    fail
fi

echo "[1/5] Installing packages (a few minutes the first time)..."
[ -x venv/bin/python ] || "$PYTHON" -m venv venv || fail
venv/bin/python -m pip install -q -r requirements.txt || fail

echo "[2/5] Preparing the settings file..."
EXPORT=""
PENDING="trackwise-export-supabase.zip"
[ -f "$PENDING" ] && EXPORT="$PENDING"
venv/bin/python deploy/prepare_env.py
case $? in
    0)
        if [ -f db.sqlite3 ]; then
            echo
            echo "This computer already has a Trackwise database (db.sqlite3)."
            read -r -p "Copy its clients, invoices and staff accounts to Supabase? [Y/n]: " MOVE
            if [ "$MOVE" != "n" ] && [ "$MOVE" != "N" ]; then
                venv/bin/python manage.py migrate --noinput || fail
                venv/bin/python manage.py export_for_server --output "$PENDING" || fail
                EXPORT="$PENDING"
            fi
        fi
        ;;
    3) ;;
    *) fail ;;
esac

while true; do
    echo
    echo "[3/5] The settings file is opening in a text editor."
    echo "      Paste your four Supabase values at the top and save (Cmd+S)."
    open -t .env 2>/dev/null || echo "      Open this file yourself: $PWD/.env"
    read -r -p "      Then come back here and press Enter: " _ || fail
    echo "[4/5] Testing the connection..."
    venv/bin/python manage.py check_database && break
done

echo "[5/5] Creating the tables in Supabase (this can take a few minutes)..."
venv/bin/python manage.py migrate --noinput || fail
if [ -n "$EXPORT" ]; then
    venv/bin/python manage.py import_from_export "$EXPORT" --yes || fail
    mv -f "$EXPORT" trackwise-export-supabase-done.zip
    echo "Your data was copied. trackwise-export-supabase-done.zip is confidential: delete it once you have checked the app."
fi
venv/bin/python manage.py upload_documents || fail
venv/bin/python manage.py populate_history --auto >/dev/null 2>&1

if ! venv/bin/python manage.py shell -c "from django.contrib.auth import get_user_model as g; raise SystemExit(0 if g().objects.filter(is_superuser=True).exists() else 1)" >/dev/null 2>&1; then
    echo
    echo "Create the administrator. Choose a username, email and a strong password (12+ characters)."
    venv/bin/python manage.py createsuperuser || fail
fi
echo
echo "Supabase is connected. To open the app, run start_mac.command."
