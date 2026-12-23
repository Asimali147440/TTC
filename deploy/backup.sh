#!/bin/sh
# Back up the database and the client document vault from the Docker install.
#   ./deploy/backup.sh                 -> backups/trackwise-YYYYmmdd-HHMM.tar.gz(.enc)
# Set BACKUP_PASSPHRASE in .env to encrypt the file (AES-256). Keep the passphrase somewhere safe:
# without it the backup cannot be restored. Copy backups off the server (another region or provider).
# Suggested crontab (02:30 Dubai):  30 22 * * * cd /opt/trackwise && ./deploy/backup.sh >> backups/backup.log 2>&1
set -eu
cd "$(dirname "$0")/.."
[ -f .env ] && . ./.env
KEEP_DAYS="${BACKUP_KEEP_DAYS:-30}"
STAMP=$(date +%Y%m%d-%H%M)
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
mkdir -p backups

docker compose exec -T db pg_dump -U "${POSTGRES_USER:-trackwise}" -d "${POSTGRES_DB:-trackwise}" --format=custom > "$WORK/database.dump"
docker compose exec -T web tar -C /data -cf - media > "$WORK/media.tar"
docker compose exec -T web python manage.py verify_audit_log > "$WORK/audit-check.txt" 2>&1 || echo "WARNING: audit log check failed" >&2

OUT="backups/trackwise-$STAMP.tar.gz"
tar -C "$WORK" -czf "$OUT" database.dump media.tar audit-check.txt
if [ -n "${BACKUP_PASSPHRASE:-}" ]; then
  openssl enc -aes-256-cbc -pbkdf2 -iter 200000 -salt -in "$OUT" -out "$OUT.enc" -pass env:BACKUP_PASSPHRASE
  rm -f "$OUT"
  OUT="$OUT.enc"
fi
chmod 600 "$OUT"
find backups -name 'trackwise-*.tar.gz*' -mtime +"$KEEP_DAYS" -delete
echo "Backup written: $OUT ($(du -h "$OUT" | cut -f1))"
