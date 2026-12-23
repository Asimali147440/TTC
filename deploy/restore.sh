#!/bin/sh
# Restore a backup made by backup.sh. THIS REPLACES the current database and documents.
#   ./deploy/restore.sh backups/trackwise-20261220-0230.tar.gz.enc
set -eu
cd "$(dirname "$0")/.."
[ -f .env ] && . ./.env
FILE="${1:?Give the backup file to restore}"
printf "This replaces ALL current data with %s. Type RESTORE to continue: " "$FILE"
read -r answer
[ "$answer" = "RESTORE" ] || { echo "Cancelled."; exit 1; }
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
case "$FILE" in
  *.enc) openssl enc -d -aes-256-cbc -pbkdf2 -iter 200000 -in "$FILE" -out "$WORK/backup.tar.gz" -pass env:BACKUP_PASSPHRASE ;;
  *) cp "$FILE" "$WORK/backup.tar.gz" ;;
esac
tar -C "$WORK" -xzf "$WORK/backup.tar.gz"

docker compose stop web scheduler
docker compose exec -T db pg_restore -U "${POSTGRES_USER:-trackwise}" -d "${POSTGRES_DB:-trackwise}" --clean --if-exists --no-owner < "$WORK/database.dump"
docker compose run --rm -T --entrypoint sh web -c "find /data/media -mindepth 1 -delete && tar -C /data -xf -" < "$WORK/media.tar"
docker compose start web scheduler
docker compose exec -T web python manage.py verify_audit_log
echo "Restore finished."
