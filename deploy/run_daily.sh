#!/bin/sh
# Scheduler container: runs `manage.py daily_jobs` every day at DAILY_JOBS_UTC_HOUR (default 3 = 07:00 Dubai).
HOUR="${DAILY_JOBS_UTC_HOUR:-3}"
while true; do
  now=$(date -u +%s)
  next=$(date -u -d "today ${HOUR}:00" +%s)
  [ "$next" -le "$now" ] && next=$(date -u -d "tomorrow ${HOUR}:00" +%s)
  echo "Next daily jobs run: $(date -u -d "@$next") UTC"
  sleep $((next - now))
  python manage.py daily_jobs || echo "daily_jobs reported a problem (see above)"
done
