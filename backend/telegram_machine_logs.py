"""Bounded Telegram delivery with durable per-node cursors; no DB or shell access."""
import re
from datetime import datetime, timedelta, timezone

from .monitor_bot import load_json, save_json

NODE_ID = re.compile(r'[a-z0-9][a-z0-9_-]{0,31}')


def short(value, size):
    value = ' '.join(str(value).split())
    return value if len(value) <= size else value[:size - 1] + '…'


def format_logs(name, node_id, rows, *, urgent=False, automatic=False):
    heading = '🚨 Log ERROR' if urgent else '📋 Log máy Ubuntu'
    parts = [f'{heading} · {short(name, 75)} ({node_id})', 'Thời gian gốc · UTC+7']
    for row in rows:
        try:
            when = datetime.fromisoformat(row['time'].replace('Z', '+00:00'))
            stamp = when.astimezone(timezone(timedelta(hours=7))).strftime('%H:%M:%S %d/%m')
        except (ValueError, KeyError, TypeError):
            stamp = 'Chưa rõ giờ'
        parts.append(f"\n{stamp} [{row['level']}] {short(row['source'], 50)}\n{short(row['message'], 140 if automatic else 260)}")
    parts.append('\nBản trích log đã nhận; xem đầy đủ trên web hoặc chọn log cũ hơn trong bot.')
    # Telegram's limit uses UTF-16 code units. No parse_mode: log text stays literal.
    return '\n'.join(parts).encode('utf-16-le')[:7600].decode('utf-16-le', 'ignore')


class MachineLogForwarder:
    def __init__(self, state_path, loader, sender):
        self.state_path, self.loader, self.sender = state_path, loader, sender
        self.state = load_json(state_path)
        if not isinstance(self.state, dict):
            self.state = {}

    def save(self):
        save_json(self.state_path, self.state)

    def tick(self, nodes, target, now, username=None):
        if not target:
            return
        nodes = [node for node in nodes if node.get('enabled', True) and NODE_ID.fullmatch(node.get('id', ''))]
        if not nodes:
            return
        if self.state.get('target') != str(target) or 'start_id' not in self.state:
            head = self.loader({})
            if head is None:
                return
            self.state = {'target': str(target), 'start_id': head['next_cursor'], 'started_at': now,
                          'nodes': {}, 'status': 'ready'}
            self.save()
            return  # Do not flood a newly connected channel with old history.
        if now < self.state.get('retry_at', 0):
            return
        offset = self.state.get('rotation', 0) % len(nodes)
        nodes = nodes[offset:] + nodes[:offset]
        sent, requests = 0, 0
        regular_due = any(now - self.state.get('nodes', {}).get(n['id'], {}).get('regular_at', self.state['started_at']) >= 60 for n in nodes)
        error_budget = 2 if regular_due else 4
        for kind in ('error', 'regular'):
            for node in nodes:
                entry = self.state.setdefault('nodes', {}).setdefault(node['id'], {})
                if kind == 'regular' and now - entry.get('regular_at', self.state['started_at']) < 60:
                    continue
                if sent >= 4 or requests >= 8 or (kind == 'error' and sent >= error_budget):
                    break
                requests += 1
                params = {'node_id': node['id'], 'kind': kind, 'limit': 12,
                          'after_id': entry.get(kind + '_id', self.state['start_id'])}
                data = self.loader(params)
                if data is None:
                    self.state['status'] = 'api_unavailable'
                    self.save()
                    continue
                rows = data['logs']
                if rows:
                    payload = {'chat_id': target,
                               'text': format_logs(node.get('name') or node['id'], node['id'], rows, urgent=kind == 'error', automatic=True),
                               'link_preview_options': {'is_disabled': True},
                               'disable_notification': kind == 'regular'}
                    if username and re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{4,31}', username):
                        payload['reply_markup'] = {'inline_keyboard': [[{'text': '📋 Xem log máy này', 'url': f"https://t.me/{username}?start=logs_{node['id']}"}]]}
                    result = self.sender(payload)
                    if not result.get('ok'):
                        delay = result.get('parameters', {}).get('retry_after', 15)
                        self.state.update(status='telegram_unavailable', retry_at=now + max(15, min(3600, int(delay))))
                        self.save()
                        return
                    sent += 1
                    self.state['last_success_at'] = datetime.now(timezone.utc).isoformat()
                entry[kind + '_id'] = data['next_cursor']
                if kind == 'regular':
                    entry['regular_at'] = now
                self.state['status'] = 'ready'
                self.save()  # Only acknowledge delivered batches (or an empty feed).
        self.state['rotation'] = (offset + 1) % len(nodes)
        self.save()

    def status(self):
        return {key: self.state.get(key) for key in ('status', 'last_success_at')}
