#!/usr/bin/env bash
# Run on VM3. A backup contains jobs, audit logs, sources and trend history.
set -euo pipefail
umask 077
[[ ${EUID} -eq 0 ]] || { echo 'Run: sudo bash deploy/backup-database.sh' >&2; exit 1; }
project_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd -- "$project_dir"
container_id="$(docker compose --env-file .env -f docker-compose.cluster.yml --profile database ps -q db)"
[[ -n "$container_id" ]] || { echo 'Database container is not running; no backup created.' >&2; exit 1; }
backup_dir="${CAREERHUB_BACKUP_DIR:-/var/backups/careerhub}"
[[ "$backup_dir" == /* ]] || { echo 'Backup directory must be absolute.' >&2; exit 1; }
install -d -m 0700 "$backup_dir"
stamp="$(date -u +%Y%m%dT%H%M%S%NZ)"
target="$backup_dir/careerhub-$stamp.dump"
partial="$target.partial"
if ! docker exec "$container_id" pg_dump -U careerhub -d careerhub --format=custom --no-owner --no-acl > "$partial"; then
    echo "Backup failed. Partial file is not a valid backup: $partial" >&2
    exit 1
fi
# Validate the archive before giving it the .dump extension.
docker exec -i "$container_id" pg_restore --list < "$partial" > "$target.toc"
grep -q 'TABLE DATA public audit_logs' "$target.toc" || { echo 'Audit log table missing from archive; inspect partial backup.' >&2; exit 1; }
mv -- "$partial" "$target"
sha256sum "$target" > "$target.sha256"
echo "Backup verified: $target"
echo 'Old backups and database records have not been removed. Copy this dump to a second machine.'
