"""Unprivileged Ubuntu agent; reads a sanitized Docker snapshot, never the socket."""
import argparse
import ipaddress
import json
import os
import platform
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

import psutil
import requests


def read_docker_snapshot(path='/run/careerhub-docker/stats.json'):
    fallback = {'available': False, 'status': 'not_configured', 'sampled_at': None,
                'total_containers': 0, 'truncated': False, 'containers': []}
    try:
        raw = Path(path).read_bytes()
        if len(raw) > 24000:
            raise ValueError('Docker snapshot too large')
        data = json.loads(raw)
        sampled = datetime.fromisoformat(data['sampled_at'])
        if sampled.tzinfo is None or not -10 <= (datetime.now(timezone.utc) - sampled).total_seconds() <= 90:
            return {**fallback, 'status': 'stale', 'sampled_at': data['sampled_at']}
        if not isinstance(data.get('containers'), list) or len(data['containers']) > 32:
            raise ValueError('Invalid Docker snapshot')
        return data
    except FileNotFoundError:
        return fallback
    except (OSError, ValueError, TypeError, KeyError):
        return {**fallback, 'status': 'unavailable'}


def collect_guest():
    if platform.system() != 'Linux' or Path('/.dockerenv').exists() or Path('/run/.containerenv').exists():
        raise RuntimeError('Run this agent directly inside the Ubuntu guest, outside Docker and Windows.')
    memory = psutil.virtual_memory()
    disks = []
    seen = set()
    for part in psutil.disk_partitions(all=False):
        if part.device in seen or part.fstype in ('tmpfs', 'devtmpfs', 'squashfs', 'overlay', 'aufs', 'iso9660'):
            continue
        try:
            usage = psutil.disk_usage(part.mountpoint)
        except OSError:
            continue
        seen.add(part.device)
        disks.append({'drive': part.mountpoint, 'total': usage.total, 'free': usage.free})
    if not disks:
        usage = psutil.disk_usage('/')
        disks = [{'drive': '/', 'total': usage.total, 'free': usage.free}]
    try:
        virtual = subprocess.run(['systemd-detect-virt'], capture_output=True, text=True, timeout=3).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        virtual = 'unknown'
    os_name = platform.system()
    if Path('/etc/os-release').exists():
        for line in Path('/etc/os-release').read_text().splitlines():
            if line.startswith('PRETTY_NAME='):
                os_name = line.split('=', 1)[1].strip('"')
    return {'platform': 'Linux', 'scope': 'guest_os', 'sampled_at': datetime.now(timezone.utc).isoformat(),
            'os_name': os_name, 'virtualization': virtual or 'unknown',
            'cpu_percent': psutil.cpu_percent(interval=1), 'logical_cpus': psutil.cpu_count(),
            'uptime_seconds': int(time.time() - psutil.boot_time()),
            'ram': {'total': memory.total, 'available': memory.available}, 'disks': disks[:32],
            'docker': read_docker_snapshot()}


def validate_hub(url):
    parsed = urlparse(url)
    if parsed.username or parsed.password or parsed.query or parsed.fragment or not parsed.hostname:
        raise ValueError('Invalid hub URL')
    if parsed.scheme == 'https':
        return
    try:
        address = ipaddress.ip_address(parsed.hostname)
        if parsed.scheme == 'http' and (address.is_private or address.is_loopback or address in ipaddress.ip_network('100.64.0.0/10')):
            return
    except ValueError:
        pass
    raise ValueError('Use HTTPS or a private/Tailscale numeric IP for the hub')


def main(config_path, once=False, dry_run=False):
    config = json.loads(Path(config_path).read_text(encoding='utf-8-sig'))
    import re
    if not re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,31}', config['node_id']) or len(config['token']) < 32:
        raise ValueError('Invalid node ID or node key')
    validate_hub(config['hub_url'])
    endpoint = config['hub_url'].rstrip('/') + '/api/system/nodes/' + config['node_id'] + '/metrics'
    while True:
        start = time.monotonic()
        try:
            metrics = collect_guest()
            if dry_run:
                print(json.dumps(metrics, ensure_ascii=True))
                return
            response = requests.post(endpoint, headers={'X-Monitor-Key': config['token']},
                                     json=metrics, timeout=(5, 8), allow_redirects=False)
            if response.status_code != 202:
                print('Metrics rejected, HTTP', response.status_code, flush=True)
                if once:
                    raise SystemExit(1)
            elif once:
                print('Guest metrics delivered.', flush=True)
        except requests.RequestException as exc:
            print(type(exc).__name__, 'telemetry not delivered; credentials hidden', flush=True)
            if once:
                raise SystemExit(1) from None
        if once:
            return
        time.sleep(max(1, max(10, int(config.get('interval', 15))) - (time.monotonic() - start)))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--config', default='/etc/careerhub-monitor/node.json')
    parser.add_argument('--once', action='store_true')
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    main(args.config, args.once, args.dry_run)
