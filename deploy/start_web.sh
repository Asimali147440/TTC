#!/bin/sh
# Container start: bring the database up to date, then serve.
set -e
python manage.py migrate --noinput
python manage.py populate_history --auto >/dev/null 2>&1 || true   # first history row for older records; skips models that have one
exec gunicorn config.wsgi:application --bind 0.0.0.0:8000 --workers "${WEB_WORKERS:-3}" --timeout 60 \
     --access-logfile - --forwarded-allow-ips="*"
