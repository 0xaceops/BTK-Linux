"""Run on the host: Windows demo or Ubuntu monitoring hub, outside Docker."""
import argparse
import json
import os
import platform
from pathlib import Path
import subprocess
import sys
import time
import threading
from datetime import datetime, timezone

import psutil
import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.monitor_alerts import AlertTracker
from backend.monitor_bot import MonitorBot, telegram_request
from backend.telegram_machine_logs import MachineLogForwarder
from backend.vm_monitoring import vm_alert_rules
from backend.resource_alerts import POLICY_SUMMARY, alert_batches

RUNTIME = ROOT / 'runtime'
METRICS = RUNTIME / 'monitoring'
SETTINGS = RUNTIME / 'telegram-monitor.json'
STATE = RUNTIME / 'monitor-state.json'
CHANNEL = RUNTIME / 'telegram-channel.json'
BOT_STATE = RUNTIME / 'telegram-bot-state.json'
LOG_STATE = RUNTIME / 'telegram-machine-log-state.json'
REQUIRED = ('api', 'worker', 'beat', 'db', 'redis', 'ai', 'public')


def utcnow():
    return datetime.now(timezone.utc).isoformat()


def read_json(path, default=None):
    try:
        return json.loads(path.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return default if default is not None else {}


def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False), encoding='utf-8')
    if os.name != 'nt' and path == METRICS / 'host.json':
        # Only this secret-free snapshot is mounted into the gateway container.
        os.chmod(temporary, 0o644)
    # Windows/Docker can briefly hold the old snapshot open.
    for attempt in range(5):
        try:
            temporary.replace(path)
            return
        except PermissionError:
            if attempt == 4:
                raise
            time.sleep(.1)


def private_env():
    result = {}
    for line in (ROOT / '.env').read_text(encoding='utf-8-sig').splitlines():
        if '=' in line and not line.lstrip().startswith('#'):
            key, value = line.split('=', 1)
            result[key.strip()] = value.strip().strip('"\'')
    return result


def command(args):
    result = subprocess.run(args, cwd=ROOT, capture_output=True, text=True, encoding='utf-8',
                            errors='replace', timeout=18,
                            creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
    if result.returncode:
        raise RuntimeError('docker_command_failed')
    return result.stdout


def docker_snapshot():
    try:
        rows = [json.loads(line) for line in command(['docker', 'compose', 'ps', '--all', '--format', 'json']).splitlines() if line.strip()]
        if len(rows) == 1 and isinstance(rows[0], list):
            rows = rows[0]
        # Historical `compose run` jobs carry the api service label but are not
        # the long-running API. Never report an exited one-off as the live API.
        rows = [row for row in rows if 'com.docker.compose.oneoff=True' not in row.get('Labels', '')]
        containers = []
        for name in REQUIRED:
            row = next((r for r in rows if r.get('Service') == name), {})
            containers.append({'service': name, 'id': row.get('ID'),
                               'state': row.get('State', 'missing'), 'health': row.get('Health', '')})
        ids = [row['id'] for row in containers if row['state'] == 'running' and row['id']]
        stats_error = False
        try:
            stats = [json.loads(line) for line in command(['docker', 'stats', '--no-stream', '--format', '{{json .}}', *ids]).splitlines() if line.strip()] if ids else []
        except (RuntimeError, subprocess.TimeoutExpired, OSError, ValueError):
            stats, stats_error = [], True
        for row in containers:
            metric = next((s for s in stats if s.get('ID') == row['id']), {})
            row.update(cpu=metric.get('CPUPerc'), memory=metric.get('MemUsage'), memory_percent=metric.get('MemPerc'))
            row.pop('id', None)
        return {'available': True, 'stats_available': not stats_error, 'containers': containers}
    except (OSError, RuntimeError, subprocess.TimeoutExpired, ValueError):
        return {'available': False, 'containers': []}


def collect(mode='test'):
    memory = psutil.virtual_memory()
    disks = []
    for partition in psutil.disk_partitions(all=False):
        if not partition.fstype or 'cdrom' in partition.opts or 'removable' in partition.opts:
            continue
        try:
            usage = psutil.disk_usage(partition.mountpoint)
            disks.append({'drive': partition.mountpoint, 'total': usage.total, 'free': usage.free,
                          'used_percent': usage.percent})
        except OSError:
            continue
    return {'sampled_at': utcnow(), 'cpu_percent': psutil.cpu_percent(interval=1),
            'environment': 'windows-test' if platform.system() == 'Windows' else 'cluster-hub' if mode == 'cluster' else 'linux-test',
            'display_name': 'Windows thử nghiệm' if platform.system() == 'Windows' else 'Máy giám sát trung tâm' if mode == 'cluster' else 'Linux thử nghiệm',
            'logical_cpus': psutil.cpu_count(), 'uptime_seconds': int(time.time() - psutil.boot_time()),
            'ram': {'total': memory.total, 'available': memory.available, 'used_percent': memory.percent},
            'disks': disks, 'docker': docker_snapshot() if mode != 'cluster' else {'available': False, 'not_collected': True, 'containers': []}, 'public_web': probe_public_web()}


def probe_public_web():
    if (RUNTIME / 'public-disabled.flag').exists():
        return {'configured': False, 'paused': True}
    try:
        url = (RUNTIME / 'public-url.txt').read_text(encoding='utf-8-sig').strip()
    except OSError:
        return {'configured': False}
    try:
        response = requests.get(url.rstrip('/') + '/health', timeout=6)
        ok = response.ok and response.json().get('status') == 'ok'
        return {'configured': True, 'available': ok, 'http_status': response.status_code}
    except (requests.RequestException, ValueError):
        return {'configured': True, 'available': False, 'http_status': None}


def fetch_internal_status(env, path, read_timeout):
    try:
        response = requests.get(env.get('CAREERHUB_API', 'http://127.0.0.1:8888').rstrip('/') + path,
                                headers={'X-Admin-Key': env['ADMIN_API_KEY']}, timeout=(2,read_timeout), allow_redirects=False)
        if response.status_code != 200:return None
        data=response.json()
        return data if isinstance(data,dict) else None
    except (requests.RequestException, KeyError, ValueError):
        return None


def fetch_system(env):
    # Full statistics query the remote database; a healthy VPN request may take
    # longer than five seconds. Keep it bounded without blocking VM navigation.
    return fetch_internal_status(env, '/api/system/status', 15)


def fetch_nodes(env):
    # VM menus only need agent samples from Redis, not SQL recruitment counts.
    data = fetch_internal_status(env, '/api/system/nodes', 5)
    return data if data is not None and isinstance(data.get('nodes'), list) else None


def fetch_crawl(env):
    data = fetch_system(env)
    return data.get('crawl') if data else None


def fetch_machine_logs(env, params, feed=False):
    try:
        response = requests.get(env.get('CAREERHUB_API', 'http://127.0.0.1:8888').rstrip('/') +
                                '/api/system/machine-logs' + ('/feed' if feed else ''), params=params,
                                headers={'X-Admin-Key': env['ADMIN_API_KEY']}, timeout=(2, 5), allow_redirects=False)
        if response.status_code != 200:
            return None
        data = response.json()
        if not isinstance(data, dict) or not isinstance(data.get('logs'), list):
            return None
        if feed and (type(data.get('next_cursor')) is not int or data['next_cursor'] < 0):
            return None
        return data
    except (requests.RequestException, KeyError, ValueError, TypeError):
        return None


def forward_machine_logs(forwarder, once=False):
    """Network delivery has its own loop so slow Telegram cannot stall telemetry."""
    while True:
        started = time.monotonic()
        try:
            env, settings = private_env(), read_json(SETTINGS)
            enabled = str(env.get('TELEGRAM_MACHINE_LOGS', '1')).lower() in ('1', 'true', 'yes')
            if enabled and settings.get('bot_token') and settings.get('chat_id'):
                target = read_json(CHANNEL).get('chat_id') or settings['chat_id']
                forwarder.tick(read_json(METRICS / 'host.json').get('nodes', []), target, time.time(),
                               username=read_json(BOT_STATE).get('bot_username'))
        except Exception as exc:
            print(type(exc).__name__, 'machine log delivery failed (credentials hidden)', flush=True)
        if once:
            return
        time.sleep(max(1, 15 - (time.monotonic() - started)))


def alert_conditions(snapshot, crawl, previous_keys=()):
    conditions = {key: None for key in previous_keys}
    conditions['CPU'] = f"CPU {snapshot['cpu_percent']:.1f}% liên tục ít nhất 5 phút." if snapshot['cpu_percent'] >= 95 else None
    ram = snapshot['ram']
    conditions['RAM'] = f"RAM dùng {ram['used_percent']:.1f}%, còn {ram['available'] / 2**30:.2f} GiB (kéo dài ít nhất 2 phút)." if ram['used_percent'] >= 95 or ram['available'] < 500 * 2**20 else None
    for disk in snapshot['disks']:
        conditions[f"Ổ {disk['drive']}"] = f"Ổ {disk['drive']} còn {disk['free'] / 2**30:.1f} GiB ({100-disk['used_percent']:.1f}%), kéo dài ít nhất 1 phút." if disk['used_percent'] >= 98 or disk['free'] < 2 * 2**30 else None
    docker = snapshot['docker']
    conditions['Docker'] = None if docker['available'] else 'Không đọc được Docker; kiểm tra Docker Desktop.'
    if docker['available']:
        for row in docker['containers']:
            conditions['Dịch vụ ' + row['service']] = f"{row['service']}: {row['state']} / {row['health'] or 'không có healthcheck'}." if row['state'] != 'running' or row['health'] == 'unhealthy' else None
    else:
        # An unavailable Docker sample does not prove individual services recovered.
        for key in list(conditions):
            if key.startswith('Dịch vụ '):
                conditions.pop(key)
    conditions['API'] = None if crawl is not None else 'Không đọc được API quản trị nội bộ.'
    public = snapshot.get('public_web', {})
    if public.get('configured'):
        conditions['Web công khai'] = None if public.get('available') else 'Link web công khai không truy cập được liên tục ít nhất 1 phút; kiểm tra Cloudflare/tunnel và mạng.'
    # Source errors/crawl progress are available on demand, never push them.
    for key in ('Crawl', 'Lỗi nguồn'):
        conditions.pop(key, None)
    if snapshot.get('environment') in ('windows-test', 'linux-test'):
        # Personal test-machine capacity must not become an Ubuntu fleet alert.
        for key in list(conditions):
            if key in ('CPU', 'RAM') or key.startswith('Ổ '):
                conditions.pop(key)
    if snapshot.get('environment') == 'cluster-hub':
        for key in list(conditions):
            if key in ('CPU', 'RAM', 'Docker') or key.startswith(('Ổ ', 'Dịch vụ ')):
                conditions.pop(key)
    return conditions


def send_telegram(settings, text, chat_id=None):
    return bool(telegram_request(settings, 'sendMessage', {'chat_id': chat_id or settings['chat_id'], 'text': text[:4000]}).get('ok'))


def save_telegram_config():
    import getpass
    import secrets
    token = getpass.getpass('Bot token (hidden): ').strip()
    if ':' not in token:
        raise SystemExit('Invalid bot token. No configuration saved.')
    try:
        base = 'https://api.telegram.org/bot' + token + '/'
        identity = requests.get(base + 'getMe', timeout=12).json()
        if not identity.get('ok'):
            raise ValueError('invalid token')
        code = 'a6_' + secrets.token_hex(6)
        print('Open this link on your phone, then press START:')
        print('https://t.me/' + identity['result']['username'] + '?start=' + code)
        input('After pressing Start, press Enter here: ')
        updates = requests.get(base + 'getUpdates', params={'limit': 100, 'timeout': 0}, timeout=12).json()
        matches = [item['message']['chat']['id'] for item in updates.get('result', [])
                   if item.get('message', {}).get('text') == '/start ' + code
                   and item['message']['chat'].get('type') == 'private']
        if not matches:
            raise ValueError('pairing not found')
        chat = str(matches[-1])
    except (requests.RequestException, ValueError, KeyError):
        raise SystemExit('Pairing failed. Use a dedicated bot without webhook/polling, open the link and press Start. No configuration saved.') from None
    settings = {'bot_token': token, 'chat_id': chat}
    if not send_telegram(settings, 'A6 CareerHub: Đã kết nối cảnh báo CPU, RAM, ổ đĩa, dịch vụ và quá trình crawl. Chỉ số chi tiết xem trong trang quản trị.'):
        raise SystemExit('Telegram rejected the test. Check token/Chat ID and press Start in your bot. No configuration saved.')
    atomic_json(SETTINGS, settings)
    print('Telegram connected. Private config saved; token was not printed.')


def main(once=False):
    saved = read_json(STATE)
    tracker = AlertTracker(saved.get('critical_alerts', saved.get('alerts')), consecutive=1, cooldown=None, max_gap=90)
    delivery = saved.get('delivery', {})
    last_target = saved.get('alert_target') or read_json(CHANNEL).get('chat_id') or read_json(SETTINGS).get('chat_id')
    log_forwarder = MachineLogForwarder(LOG_STATE,
        lambda params: fetch_machine_logs(private_env(), params, feed=True),
        lambda payload: telegram_request(read_json(SETTINGS), 'sendMessage', payload))
    def public_url():
        if (RUNTIME / 'public-disabled.flag').exists():
            return ''
        try:
            return (RUNTIME / 'public-url.txt').read_text(encoding='utf-8-sig').strip()
        except OSError:
            return ''
    if not once:
        bot = MonitorBot(SETTINGS, BOT_STATE, CHANNEL, METRICS / 'host.json',
                         lambda: fetch_crawl(private_env()), public_url,
                         log_loader=lambda params: fetch_machine_logs(private_env(), params),
                         system_loader=lambda: fetch_nodes(private_env()))
        threading.Thread(target=bot.run, daemon=True, name='telegram-menu').start()
        threading.Thread(target=forward_machine_logs, args=(log_forwarder,), daemon=True, name='telegram-machine-logs').start()
    while True:
        tick = time.monotonic()
        try:
            env = private_env()
            settings = read_json(SETTINGS)
            configured = bool(settings.get('bot_token') and settings.get('chat_id'))
            snapshot = collect(mode=env.get('MONITOR_MODE', 'test'))
            system = fetch_system(env)
            crawl = system.get('crawl') if system else None
            snapshot['nodes'] = system.get('nodes', []) if system else []
            channel = read_json(CHANNEL)
            target = channel.get('chat_id') or settings.get('chat_id')
            if target != last_target:
                tracker.records.clear()
                last_target = target
            conditions = alert_conditions(snapshot, crawl, tracker.records)
            vm_rules = vm_alert_rules(snapshot['nodes'])
            vm_conditions = {key:value['message'] if value else None for key,value in vm_rules.items()}
            # Preserve prior node overload state when its current sample is stale.
            for key in list(conditions):
                if key.startswith('VM ') and key not in vm_conditions:
                    conditions.pop(key)
                    if key in tracker.records:
                        tracker.records[key]['count'] = 0
                        tracker.records[key].pop('first_seen', None)
            conditions.update(vm_conditions)
            tracker.sustain_seconds = {key: 0 if key.endswith('mất tín hiệu') else 300 if key == 'CPU' or key.endswith(' · CPU') else 120 if key == 'RAM' or key.endswith(' · RAM') else 60 for key in conditions}
            tracker.sustain_seconds.update({key:value['seconds'] for key,value in vm_rules.items() if value})
            tracker.severity={key:value['level'] for key,value in vm_rules.items() if value}
            events = tracker.evaluate(conditions, time.time())
            # Recoveries only reset incident state; they are not emergencies.
            tracker.acknowledge([e for e in events if e['recovery']], time.time())
            urgent = [e for e in events if not e['recovery']]
            if urgent and configured:
                for index,(message,batch) in enumerate(alert_batches(urgent)):
                    if index>=4:break  # Pending events remain unacknowledged for the next loop.
                    delivered = send_telegram(settings,message,target)
                    delivery = {'last_attempt_at':utcnow(),'success':delivered,
                                'last_success_at':utcnow() if delivered else delivery.get('last_success_at')}
                    if delivered:tracker.acknowledge(batch,time.time())
                    else:break
            bot_status = read_json(BOT_STATE)
            logs_enabled = str(env.get('TELEGRAM_MACHINE_LOGS', '1')).lower() in ('1', 'true', 'yes')
            snapshot['telegram'] = {'configured': configured, 'policy': 'emergency_only',
                                    'bot_username': bot_status.get('bot_username'),
                                    'machine_logs_enabled': logs_enabled,
                                    'machine_logs_delivery': log_forwarder.status(),
                                    'menu_status': bot_status.get('poll_status', 'starting'),
                                    'channel_connected': bool(channel.get('chat_id')), 'channel_title': channel.get('title'), **delivery}
            snapshot['telegram']['resource_policy']=POLICY_SUMMARY
            snapshot['alerts'] = [{'key': key, 'message': value} for key, value in conditions.items() if value]
            atomic_json(METRICS / 'host.json', snapshot)
            atomic_json(STATE, {'critical_alerts': tracker.records, 'delivery': delivery, 'alert_target': target})
        except Exception as exc:
            print(utcnow(), type(exc).__name__, 'monitor sample failed', flush=True)
        if once:
            break
        time.sleep(max(1, 15 - (time.monotonic() - tick)))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--once', action='store_true')
    parser.add_argument('--configure-telegram', action='store_true')
    args = parser.parse_args()
    if args.configure_telegram:
        save_telegram_config()
    else:
        main(args.once)
