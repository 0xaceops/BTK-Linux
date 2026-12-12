"""Fixed root reader: recent service and CareerHub container logs, no remote commands."""
import hashlib
import json
import os
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path

UNITS = ('docker.service', 'containerd.service', 'tailscaled.service', 'ssh.service',
         'careerhub-vm-agent.service', 'careerhub-monitor-hub.service',
         'careerhub-backup.service')
OUTPUT = Path('/run/careerhub-logs/events.json')


def sanitize(message):
    text = str(message)
    if 'PRIVATE KEY' in text or re.search(r'(?i)(?:password|passwd|secret(?:[_-]?key)?|token|authorization|api[_-]?key|database_url|redis_url|cookie)[\s\"\x27]*[=:]', text):
        return '[REDACTED: dòng có thể chứa thông tin xác thực]'
    text = re.sub(r'(?<!\d)\d{6,12}:[A-Za-z0-9_-]{25,}\b', '[REDACTED]', text)
    text = re.sub(r'(?i)\bBearer\s+\S+', 'Bearer [REDACTED]', text)
    text = re.sub(r'(\w+://)[^\s/@]+:[^\s/@]+@', r'\1[REDACTED]@', text)
    text = ''.join(c for c in text if c in '\t' or ord(c) >= 32)
    return text.encode('utf-8')[:700].decode('utf-8', 'ignore')[:500]


def run(args):
    result = subprocess.run(args, capture_output=True, timeout=4,
                            env={'PATH': '/usr/bin:/bin', 'LANG': 'C.UTF-8', 'HOME': '/nonexistent', 'DOCKER_CONFIG': '/nonexistent'})
    if result.returncode:
        raise OSError('Local log reader unavailable')
    return result.stdout.decode('utf-8', 'replace')


def event(source, stamp, message, identity, level='INFO'):
    return {'event_id': hashlib.sha256(identity.encode()).hexdigest(), 'time': stamp,
            'source': source, 'level': level, 'message': sanitize(message)}


def collect(read=run):
    events, errors = [], []
    try:
        args = ['/usr/bin/journalctl', '--no-pager', '--output=json', '--since=3 days ago', '-n', '40']
        for unit in UNITS:
            args += ['-u', unit]
        for line in read(args).splitlines():
            row = json.loads(line)
            unit = row.get('_SYSTEMD_UNIT', '')
            if unit not in UNITS:
                unit = row.get('UNIT', '')
            if unit not in UNITS:
                continue
            stamp = datetime.fromtimestamp(int(row['__REALTIME_TIMESTAMP']) / 1e6, timezone.utc).isoformat()
            priority = int(row.get('PRIORITY', 6))
            events.append(event(unit, stamp, row.get('MESSAGE', ''), row['__CURSOR'],
                                'ERROR' if priority <= 3 else 'WARN' if priority == 4 else 'INFO'))
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired):
        errors.append('journal')
    try:
        docker = ['/usr/bin/docker', '--host', 'unix:///var/run/docker.sock']
        # Only this project's named Compose services. Never inspect env or execute in a container.
        output = read(docker + ['ps', '-a', '--filter', 'label=com.docker.compose.service',
                                '--format', '{{json .}}'])
        containers = []
        services = {'gateway', 'web', 'crawler', 'scheduler', 'db', 'redis', 'ai', 'bot', 'monitoring', 'chatbot', 'ollama'}
        for line in output.splitlines():
            row = json.loads(line)
            labels = dict(item.split('=', 1) for item in row.get('Labels', '').split(',') if '=' in item)
            project = labels.get('com.docker.compose.project', '')
            config = labels.get('com.docker.compose.project.config_files', '')
            recognized = project in ('btk-linux', 'btk-linux-main', 'careerhub') or 'docker-compose.cluster.yml' in config
            if recognized and labels.get('com.docker.compose.service') in services:
                containers.append((row['ID'], row['Names']))
        containers = containers[:6]
        for cid, name in containers:
            if not re.fullmatch(r'[a-f0-9]{12,64}', cid):
                continue
            try:
                # Docker writes stderr logs to stderr; the reader below combines both streams.
                lines = read(docker + ['logs', '--timestamps', '--since', '72h', '--tail', '4', cid])
                for line in lines.splitlines():
                    stamp, _, message = line.partition(' ')
                    # Docker uses nanoseconds; Ubuntu 22.04 Python 3.10 expects microseconds.
                    stamp = re.sub(r'(\.\d{6})\d+(?=[+-])', r'\1', stamp.replace('Z', '+00:00'))
                    parsed = datetime.fromisoformat(stamp)
                    if parsed.tzinfo is None:
                        continue
                    level = 'ERROR' if re.search(r'\b(ERROR|CRITICAL|FATAL|Traceback)\b', message, re.I) else 'WARN' if re.search(r'\bWARN(?:ING)?\b', message, re.I) else 'INFO'
                    events.append(event('docker/' + name[:90], parsed.isoformat(), message, cid + ':' + line, level))
            except (OSError, ValueError, subprocess.TimeoutExpired):
                errors.append('docker/' + name[:90])
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired):
        errors.append('docker')
    events.sort(key=lambda item: item['time'])
    return {'sampled_at': datetime.now(timezone.utc).isoformat(), 'status': 'partial' if errors else 'ok',
            'unavailable': errors, 'events': events[-64:]}


def main():
    # Docker log messages may use either stream; combine them only for the fixed logs command.
    def reader(args):
        if len(args) > 3 and args[3] == 'logs':
            result = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=4,
                                    env={'PATH': '/usr/bin:/bin', 'LANG': 'C.UTF-8', 'HOME': '/nonexistent', 'DOCKER_CONFIG': '/nonexistent'})
            if result.returncode:
                raise OSError('Container logs unavailable')
            return result.stdout.decode('utf-8', 'replace')
        return run(args)
    data = collect(reader)
    OUTPUT.parent.mkdir(mode=0o750, parents=True, exist_ok=True)
    temporary = OUTPUT.with_suffix('.tmp')
    temporary.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
    os.chmod(temporary, 0o640)
    temporary.replace(OUTPUT)


if __name__ == '__main__':
    main()
