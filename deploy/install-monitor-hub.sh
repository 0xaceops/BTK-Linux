#!/usr/bin/env bash
set -euo pipefail
umask 027
[[ ${EUID} -eq 0 ]] || { echo 'Run using sudo.' >&2; exit 1; }
project_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd -- "$project_dir"
python3 deploy/check_cluster.py --role monitoring --check-bind --network
apt-get update
apt-get install -y python3-venv
id careerhub-monitor >/dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin careerhub-monitor
if [[ "$project_dir" != /opt/careerhub ]]; then
    # Install root-owned program files, not the checkout's .git or Web secrets.
    python3 - "$project_dir" <<'PY'
import os, shutil, sys
from pathlib import Path
source, target = Path(sys.argv[1]), Path('/opt/careerhub')
target.mkdir(exist_ok=True, mode=0o755)
target.chmod(0o755)
os.chown(target,0,0)
for folder in ('backend', 'deploy'):
    (target/folder).mkdir(exist_ok=True, mode=0o755)
    (target/folder).chmod(0o755)
    os.chown(target/folder,0,0)
for file in (source/'backend').glob('*.py'):
    shutil.copyfile(file,target/'backend'/file.name)
    (target/'backend'/file.name).chmod(0o644)
    os.chown(target/'backend'/file.name,0,0)
for name in ('host_monitor.py','check_cluster.py','check-monitor-bot.py','requirements-monitor.txt','careerhub-monitor-hub.service'):
    shutil.copyfile(source/'deploy'/name,target/'deploy'/name)
    (target/'deploy'/name).chmod(0o644)
    os.chown(target/'deploy'/name,0,0)
sys.path.insert(0,str(source))
from deploy.check_cluster import read_env
settings=read_env(source/'.env')
keys=('WEB_IP','CRAWLER_IP','DATA_IP','AI_IP','MONITOR_IP','MONITOR_MODE','CAREERHUB_API','ADMIN_API_KEY','TELEGRAM_MACHINE_LOGS')
(target/'.env').write_text(''.join(f'{k}={settings[k]}\n' for k in keys if k in settings),encoding='utf-8')
(target/'.env').chmod(0o640)
os.chown(target/'.env',0,0)
(target/'runtime').mkdir(exist_ok=True,mode=0o750)
for name in ('telegram-monitor.json','telegram-channel.json','telegram-bot-state.json','telegram-machine-log-state.json','monitor-state.json','public-url.txt','public-disabled.flag'):
    existing, destination=source/'runtime'/name,target/'runtime'/name
    if existing.is_file() and not destination.exists():
        shutil.copyfile(existing,destination)
        destination.chmod(0o600)
PY
    cd /opt/careerhub
fi
python3 -m venv .venv-monitor
.venv-monitor/bin/pip install -r deploy/requirements-monitor.txt
chmod 0755 /opt/careerhub
chgrp -Rh careerhub-monitor .venv-monitor
chmod -R g+rX .venv-monitor
install -d -o careerhub-monitor -g careerhub-monitor -m 0750 runtime
install -d -o careerhub-monitor -g careerhub-monitor -m 0755 runtime/monitoring
chgrp careerhub-monitor .env
chmod 0640 .env
for file in telegram-monitor.json telegram-channel.json telegram-bot-state.json telegram-machine-log-state.json monitor-state.json public-url.txt public-disabled.flag; do
    if [[ -f "runtime/$file" ]]; then
        chown careerhub-monitor:careerhub-monitor "runtime/$file"
        chmod 0600 "runtime/$file"
    fi
done
install -m 0644 deploy/careerhub-monitor-hub.service /etc/systemd/system/careerhub-monitor-hub.service
sudo -u careerhub-monitor .venv-monitor/bin/python -c 'import psutil, requests'
systemctl daemon-reload
systemctl enable --now careerhub-monitor-hub.service
systemctl restart careerhub-monitor-hub.service
systemctl --no-pager status careerhub-monitor-hub.service
if [[ ! -f runtime/telegram-monitor.json ]]; then
    echo 'Telegram is not paired yet. Run:'
    echo 'sudo -u careerhub-monitor /opt/careerhub/.venv-monitor/bin/python /opt/careerhub/deploy/host_monitor.py --configure-telegram'
fi
echo 'On VM1 Web, set HOST_METRICS_DIR=/opt/careerhub/runtime/monitoring in its .env, then run start-cluster.sh web --no-build.'
