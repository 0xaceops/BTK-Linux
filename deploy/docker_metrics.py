"""Root-owned, fixed Docker reader. Publishes only resource counters, never env/logs."""
import json
import math
import os
from pathlib import Path
import re
import subprocess
from datetime import datetime, timezone

OUTPUT = Path('/run/careerhub-docker/stats.json')
MAX_CONTAINERS = 32
STATES = {'running', 'exited', 'paused', 'restarting', 'dead', 'created', 'removing'}


def size_bytes(value):
    match = re.fullmatch(r'\s*(\d+(?:\.\d+)?)\s*(B|kB|KB|MB|GB|TB|KiB|MiB|GiB|TiB)\s*', value)
    if not match:
        return None
    units = {'B': 1, 'kB': 1000, 'KB': 1000, 'MB': 1000**2, 'GB': 1000**3,
             'TB': 1000**4, 'KiB': 1024, 'MiB': 1024**2, 'GiB': 1024**3, 'TiB': 1024**4}
    return int(float(match[1]) * units[match[2]])


def counters(row):
    try:
        cpu = float(str(row.get('CPUPerc', '')).removesuffix('%'))
        if not math.isfinite(cpu) or cpu < 0:
            cpu = None
    except ValueError:
        cpu = None
    parts = str(row.get('MemUsage', '')).split('/')
    used, limit = (size_bytes(part) for part in parts) if len(parts) == 2 else (None, None)
    if used is None or limit is None or limit <= 0 or used > limit:
        used = limit = None
    return {'cpu_percent': cpu, 'memory_used': used, 'memory_limit': limit}


def run_docker(args):
    # Ignore the caller's Docker context, environment and configuration directory.
    result = subprocess.run(['/usr/bin/docker', '--host', 'unix:///var/run/docker.sock', *args],
                            capture_output=True, text=True, timeout=12,
                            env={'PATH': '/usr/bin:/bin', 'LANG': 'C', 'HOME': '/nonexistent', 'DOCKER_CONFIG': '/nonexistent'})
    if result.returncode:
        raise OSError('Docker counters unavailable')
    return result.stdout


def json_lines(output):
    rows = [json.loads(line) for line in output.splitlines() if line.strip()]
    if not all(isinstance(row, dict) for row in rows):
        raise ValueError('Invalid Docker output')
    return rows


def collect(read=run_docker):
    result = {'available': False, 'status': 'unavailable', 'sampled_at': datetime.now(timezone.utc).isoformat(),
              'total_containers': 0, 'truncated': False, 'containers': []}
    try:
        rows = json_lines(read(['ps', '--all', '--no-trunc', '--format',
                                '{"ID":{{json .ID}},"Names":{{json .Names}},"State":{{json .State}},"Status":{{json .Status}}}']))
        rows.sort(key=lambda row: str(row.get('Names', '')))
        result['total_containers'] = len(rows)
        result['truncated'] = len(rows) > MAX_CONTAINERS
        selected = rows[:MAX_CONTAINERS]
        stats = {}
        # Only IDs supplied by Docker itself can become arguments to the fixed stats command.
        ids = [row['ID'] for row in selected if row.get('State') == 'running' and re.fullmatch(r'[a-f0-9]{12,64}', str(row.get('ID', '')))]
        stats_failed = False
        if ids:
            try:
                stats = {str(row.get('ID') or row.get('Container', ''))[:12]: row
                         for row in json_lines(read(['stats', '--no-stream', '--no-trunc', '--format',
                                                     '{"ID":{{json .ID}},"CPUPerc":{{json .CPUPerc}},"MemUsage":{{json .MemUsage}}}', *ids]))}
            except (OSError, ValueError, subprocess.TimeoutExpired):
                stats_failed = True
        for row in selected:
            container_id = str(row.get('ID', ''))
            if not re.fullmatch(r'[a-f0-9]{12,64}', container_id):
                raise ValueError('Invalid container ID')
            state = row.get('State') if row.get('State') in STATES else 'unknown'
            status = str(row.get('Status', '')).lower()
            health = ('unhealthy' if '(unhealthy)' in status else 'healthy' if '(healthy)' in status
                      else 'starting' if '(health: starting)' in status else 'none')
            values = counters(stats.get(container_id[:12], {})) if state == 'running' else counters({})
            if state == 'running' and (values['cpu_percent'] is None or values['memory_used'] is None):
                stats_failed = True
            result['containers'].append({'id': container_id[:12], 'name': str(row.get('Names', container_id[:12]))[:100],
                                         'state': state, 'health': health, **values})
        result.update(available=True, status='partial' if stats_failed else 'ok')
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired):
        result.update(available=False, status='unavailable', containers=[], total_containers=0, truncated=False)
    return result


def main():
    snapshot = collect()
    OUTPUT.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
    temporary = OUTPUT.with_suffix('.tmp')
    temporary.write_text(json.dumps(snapshot, ensure_ascii=True), encoding='utf-8')
    os.chmod(temporary, 0o644)
    temporary.replace(OUTPUT)


if __name__ == '__main__':
    main()
