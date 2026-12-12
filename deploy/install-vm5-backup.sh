#!/usr/bin/env bash
# Install only on VM5. Keep existing private configuration and password.
set -euo pipefail
umask 077
[[ ${EUID} -eq 0 ]] || { echo 'Run: sudo bash deploy/install-vm5-backup.sh' >&2; exit 1; }
project_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
command -v python3 >/dev/null
command -v docker >/dev/null
command -v systemctl >/dev/null
docker info >/dev/null
install -d -m 0755 /opt/careerhub-backup
install -d -m 0700 /etc/careerhub-backup
if [[ ! -e /etc/careerhub-backup/backup.json ]]; then
    install -m 0600 "$project_dir/deploy/cluster/backup.json.example" /etc/careerhub-backup/backup.json
fi
install -m 0755 "$project_dir/deploy/vm5_backup.py" /opt/careerhub-backup/vm5_backup.py
python3 /opt/careerhub-backup/vm5_backup.py --validate-config
backup_dir="$(python3 -c 'import json; print(json.load(open("/etc/careerhub-backup/backup.json"))["backup_dir"])')"
install -d -m 0700 "$backup_dir"
docker pull postgres:16-alpine
python3 - "$project_dir" "$backup_dir" <<'PY'
from pathlib import Path
import sys
source,directory=Path(sys.argv[1]),sys.argv[2]
value=(source/'deploy/careerhub-backup.service').read_text()
Path('/etc/systemd/system/careerhub-backup.service').write_text(value.replace('ReadWritePaths=/var/backups/careerhub-vm5','ReadWritePaths='+directory))
Path('/etc/systemd/system/careerhub-backup.timer').write_text((source/'deploy/careerhub-backup.timer').read_text())
PY
chmod 0644 /etc/systemd/system/careerhub-backup.{service,timer}
systemctl daemon-reload
echo 'Installed. Existing config/pgpass retained. Timer is not enabled by the installer.'
echo 'Next: configure password, --check, start service once, then enable the timer.'
echo 'See deploy/VM5-BACKUP.md. Do not use start-cluster.sh monitoring/node5 for this VM.'
