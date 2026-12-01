#!/usr/bin/env bash
set -euo pipefail
if [[ ${EUID} -ne 0 ]]; then echo 'Run using sudo and pass the node config path.' >&2; exit 1; fi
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
python3 -m venv /opt/careerhub-monitor/venv
/opt/careerhub-monitor/venv/bin/pip install -r "$script_dir/requirements-monitor.txt"
install -m 0640 -o root -g careerhub-monitor "$config_source" /etc/careerhub-monitor/node.json
install -m 0644 "$script_dir/careerhub-vm-agent.service" /etc/systemd/system/careerhub-vm-agent.service
systemctl daemon-reload
systemctl enable --now careerhub-vm-agent.service
systemctl --no-pager status careerhub-vm-agent.service
