#!/usr/bin/env bash
set -euo pipefail
if [[ ${EUID} -ne 0 ]]; then echo 'Run using sudo and pass the node config path.' >&2; exit 1; fi
# Private JSON preparation can leave the caller's umask at 077. Code/venv must
# remain executable by the service account; credentials below have explicit modes.
umask 022
config_source="$(realpath "${1:?Usage: sudo bash deploy/install-ubuntu-agent.sh /path/to/node.json}")"
script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
[[ -f /etc/os-release ]] && . /etc/os-release
[[ "${ID:-}" == ubuntu ]] || { echo 'This installer targets Ubuntu Server.' >&2; exit 1; }
[[ ! -f /.dockerenv ]] || { echo 'Install inside the VM OS, outside Docker.' >&2; exit 1; }
apt-get update
apt-get install -y python3-venv
id careerhub-monitor >/dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin careerhub-monitor
install -d -m 0755 /opt/careerhub-monitor
install -d -m 0750 -o root -g careerhub-monitor /etc/careerhub-monitor
install -m 0644 "$script_dir/ubuntu_agent.py" /opt/careerhub-monitor/ubuntu_agent.py
install -m 0644 -o root -g root "$script_dir/docker_metrics.py" /opt/careerhub-monitor/docker_metrics.py
install -m 0644 -o root -g root "$script_dir/machine_logs.py" /opt/careerhub-monitor/machine_logs.py
/usr/bin/python3 -m venv /opt/careerhub-monitor/venv
/opt/careerhub-monitor/venv/bin/python -m pip install -r "$script_dir/requirements-monitor.txt"
# Repair a pre-existing root-only venv too. Never follow links into system Python
# and never loosen the node credential directory or grant group write to code.
chgrp -Rh careerhub-monitor /opt/careerhub-monitor/venv
chmod -R g+rX /opt/careerhub-monitor/venv
runuser -u careerhub-monitor -- /opt/careerhub-monitor/venv/bin/python -c 'import psutil, requests'
if [[ "$config_source" != /etc/careerhub-monitor/node.json ]]; then
    install -m 0640 -o root -g careerhub-monitor "$config_source" /etc/careerhub-monitor/node.json
else
    chown root:careerhub-monitor /etc/careerhub-monitor/node.json
    chmod 0640 /etc/careerhub-monitor/node.json
fi
install -m 0644 "$script_dir/careerhub-vm-agent.service" /etc/systemd/system/careerhub-vm-agent.service
install -m 0644 "$script_dir/careerhub-docker-metrics.service" /etc/systemd/system/careerhub-docker-metrics.service
install -m 0644 "$script_dir/careerhub-docker-metrics.timer" /etc/systemd/system/careerhub-docker-metrics.timer
install -m 0644 "$script_dir/careerhub-machine-logs.service" /etc/systemd/system/careerhub-machine-logs.service
install -m 0644 "$script_dir/careerhub-machine-logs.timer" /etc/systemd/system/careerhub-machine-logs.timer
systemctl daemon-reload
systemctl enable --now careerhub-docker-metrics.timer
systemctl start careerhub-docker-metrics.service
systemctl enable --now careerhub-machine-logs.timer
systemctl start careerhub-machine-logs.service
systemctl enable careerhub-vm-agent.service
systemctl reset-failed careerhub-vm-agent.service
systemctl restart careerhub-vm-agent.service
systemctl --no-pager status careerhub-vm-agent.service
