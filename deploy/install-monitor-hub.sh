#!/usr/bin/env bash
set -euo pipefail
[[ ${EUID} -eq 0 ]] || { echo 'Run using sudo.' >&2; exit 1; }
project_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
[[ "$project_dir" == /opt/careerhub ]] || { echo 'Place this checkout at /opt/careerhub for the supplied systemd unit.' >&2; exit 1; }
cd -- "$project_dir"
python3 deploy/check_cluster.py --role monitoring --check-bind --network
apt-get update
apt-get install -y python3-venv
id careerhub-monitor >/dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin careerhub-monitor
python3 -m venv .venv-monitor
.venv-monitor/bin/pip install -r deploy/requirements-monitor.txt
install -d -o careerhub-monitor -g careerhub-monitor -m 0750 runtime
install -d -o careerhub-monitor -g careerhub-monitor -m 0755 runtime/monitoring
chgrp careerhub-monitor .env
chmod 0640 .env
for file in telegram-monitor.json telegram-channel.json telegram-bot-state.json monitor-state.json; do
    if [[ -f "runtime/$file" ]]; then
        chown careerhub-monitor:careerhub-monitor "runtime/$file"
        chmod 0600 "runtime/$file"
    fi
done
install -m 0644 deploy/careerhub-monitor-hub.service /etc/systemd/system/careerhub-monitor-hub.service
systemctl daemon-reload
systemctl enable --now careerhub-monitor-hub.service
systemctl --no-pager status careerhub-monitor-hub.service
