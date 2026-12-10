import json
import threading
from datetime import datetime, timezone
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import app
from backend.machine_logs import event_feed, query_events
from backend.models import Base, MachineLog
from backend.monitor_bot import MonitorBot, save_json
from backend.telegram_machine_logs import MachineLogForwarder, format_logs
from deploy.host_monitor import fetch_machine_logs
from deploy import host_monitor


def row(identity, node='vm1', level='INFO'):
    return {'id': identity, 'event_id': f'{identity:064x}', 'node_id': node, 'level': level,
            'source': 'docker/btk-linux-worker-1', 'time': datetime.now(timezone.utc).isoformat(),
            'message': f'Task {identity} completed'}


def factory():
    engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)


def populate(db, rows):
    for value in rows:
        db.add(MachineLog(**{**value, 'time': datetime.fromisoformat(value['time'])}))
    db.commit()


def test_feed_is_private_baselines_without_replaying_history_and_does_not_skip_pages():
    make = factory()
    with make() as db:
        populate(db, [row(i, 'vm1' if i % 2 else 'vm2', 'ERROR' if i % 3 == 0 else 'INFO') for i in range(1, 19)])
        assert event_feed(db, {})['next_cursor'] == 18
        assert event_feed(db, {})['logs'] == []
        first = event_feed(db, {'after_id': 0, 'node_id': 'vm1', 'kind': 'regular', 'limit': 2})
        assert [r['id'] for r in first['logs']] == [1, 5] and first['has_more']
        second = event_feed(db, {'after_id': first['next_cursor'], 'node_id': 'vm1', 'kind': 'regular', 'limit': 20})
        assert [r['id'] for r in second['logs']] == [7, 11, 13, 17]
        assert second['next_cursor'] == 18
        reset = event_feed(db, {'after_id': 9999})
        assert reset['reset_required'] and reset['next_cursor'] == 18
        recent = query_events(db, {'node_id': 'vm1', 'cursor': '1', 'limit': 3})
        assert [r['id'] for r in recent['logs']] == [17, 15, 13]
        older = query_events(db, {'node_id': 'vm1', 'cursor': '1', 'limit': 3, 'before_id': recent['next_before_id']})
        assert [r['id'] for r in older['logs']] == [11, 9, 7]
    with patch('app.Session', make), app.test_client() as client:
        assert client.get('/api/system/machine-logs/feed').status_code == 401
        with client.session_transaction() as session: session['is_admin'] = True
        response = client.get('/api/system/machine-logs/feed?after_id=0&limit=2')
        assert response.status_code == 200 and 'no-store' in response.headers['Cache-Control']
        for query in ('after_id=-1', 'after_id=9223372036854775808', 'limit=999', 'kind=unsafe'):
            assert client.get('/api/system/machine-logs/feed?' + query).status_code == 422


class FakeFeed:
    def __init__(self): self.rows = []; self.fail = False
    def __call__(self, params):
        if self.fail: return None
        head = max((r['id'] for r in self.rows), default=0)
        if 'after_id' not in params: return {'logs': [], 'next_cursor': head}
        rows = [r for r in self.rows if r['id'] > params['after_id'] and r['node_id'] == params['node_id']
                and (r['level'] == 'ERROR') == (params['kind'] == 'error')]
        limit = params['limit']; more = len(rows) > limit; rows = rows[:limit]
        return {'logs': rows, 'next_cursor': rows[-1]['id'] if more else head, 'has_more': more}


def test_forwarder_sends_normal_and_errors_to_channel_with_restart_dedup_and_per_vm_batching(tmp_path):
    feed, calls = FakeFeed(), []
    nodes = [{'id': 'vm1', 'name': 'Web'}, {'id': 'vm2', 'name': 'Data'}]
    def send(payload): calls.append(payload); return {'ok': True}
    feed.rows = [row(1)]
    forwarder = MachineLogForwarder(tmp_path / 'cursor.json', feed, send)
    forwarder.tick(nodes, -1001, 100, 'test_careerhub_bot')
    assert calls == []  # Existing history stays available via the menu, not re-sent.
    feed.rows += [row(2), row(3, level='ERROR'), row(4, node='vm2', level='WARN')]
    forwarder.tick(nodes, -1001, 115, 'test_careerhub_bot')
    assert len(calls) == 1 and '[ERROR]' in calls[0]['text']
    assert calls[0]['chat_id'] == -1001 and not calls[0]['disable_notification']
    assert calls[0]['reply_markup']['inline_keyboard'][0][0]['url'].endswith('start=logs_vm1')
    forwarder.tick(nodes, -1001, 160)
    assert len(calls) == 3
    assert all(p['disable_notification'] for p in calls[1:])
    assert 'Web (vm1)' in calls[1]['text'] or 'Web (vm1)' in calls[2]['text']
    assert all(not ('Task 2' in p['text'] and 'Task 4' in p['text']) for p in calls)
    restarted = MachineLogForwarder(tmp_path / 'cursor.json', feed, send)
    restarted.tick(nodes, -1001, 300)
    assert len(calls) == 3
    restarted.tick(nodes, -1002, 301)
    assert len(calls) == 3  # New destination also starts at the live boundary.


def test_failed_delivery_retries_same_batch_and_respects_telegram_retry_after(tmp_path):
    feed, calls = FakeFeed(), []
    succeed = False
    def send(payload):
        calls.append(payload)
        return {'ok': True} if succeed else {'ok': False, 'parameters': {'retry_after': 90}}
    forwarder = MachineLogForwarder(tmp_path / 'cursor.json', feed, send)
    nodes = [{'id': 'vm1'}]
    forwarder.tick(nodes, 11, 0)
    feed.rows.append(row(1, level='ERROR'))
    forwarder.tick(nodes, 11, 15)
    assert forwarder.state['nodes']['vm1'].get('error_id', 0) == 0
    succeed = True
    forwarder.tick(nodes, 11, 30)
    assert len(calls) == 1
    forwarder.tick(nodes, 11, 105)
    assert len(calls) == 2 and calls[0]['text'] == calls[1]['text']
    assert forwarder.state['nodes']['vm1']['error_id'] == 1
    feed.fail = True
    forwarder.tick(nodes, 11, 120)
    assert forwarder.state['nodes']['vm1']['error_id'] == 1


def test_regular_stream_is_not_starved_by_busy_error_stream_and_work_is_bounded(tmp_path):
    feed, calls = FakeFeed(), []
    nodes = [{'id': 'vm' + str(i)} for i in range(1, 6)]
    forwarder = MachineLogForwarder(tmp_path / 'cursor.json', feed, lambda p: calls.append(p) or {'ok': True})
    forwarder.tick(nodes, 11, 0)
    for i, node in enumerate(nodes):
        feed.rows.extend([row(i * 2 + 1, node=node['id'], level='ERROR'), row(i * 2 + 2, node=node['id'])])
    forwarder.tick(nodes, 11, 60)
    assert len(calls) <= 4 and any(p['disable_notification'] for p in calls)


def test_bot_logs_picker_deep_links_filters_and_membership_are_checked_before_loading(tmp_path):
    paths = [tmp_path / name for name in ('settings', 'state', 'channel', 'snapshot')]
    save_json(paths[0], {'chat_id': '11', 'bot_token': 'test-only'})
    save_json(paths[3], {'nodes': [{'id': 'vm1', 'name': 'Web'}]})
    calls, loads = [], []
    def telegram(method, payload): calls.append((method, payload)); return {'ok': True}
    def loader(params): loads.append(params); return {'logs': [row(9)], 'next_before_id': 9}
    bot = MonitorBot(*paths, lambda: {}, lambda: 'https://example.com', call=telegram, log_loader=loader)
    def message(user, text): return {'message': {'from': {'id': user}, 'chat': {'id': user, 'type': 'private'}, 'text': text}}
    def callback(user, value): return {'callback_query': {'id': '1', 'from': {'id': user}, 'data': value, 'message': {'message_id': 1, 'chat': {'id': user, 'type': 'private'}}}}
    bot.handle(message(44, '/start logs_vm1'))
    assert loads == []
    bot.handle(message(11, '/logs'))
    assert any(b.get('callback_data') == 'ml:vm1:all:0' for r in calls[-1][1]['reply_markup']['inline_keyboard'] for b in r)
    bot.handle(message(11, '/start logs_vm1'))
    assert loads[-1]['node_id'] == 'vm1'
    assert any(b.get('callback_data') == 'ml:vm1:all:9' for r in calls[-1][1]['reply_markup']['inline_keyboard'] for b in r)
    bot.handle(callback(11, 'ml:vm1:ERROR:9'))
    assert loads[-1]['level'] == 'ERROR' and loads[-1]['before_id'] == 9
    count = len(loads)
    for value in ('ml:vm1:unsafe:0', 'ml:../secret:all:0', 'ml:vm1:all:99999999999999999999', 'ml:unknown:all:0'):
        bot.handle(callback(11, value))
    assert len(loads) == count
    assert all('test-only' not in str(p) for _, p in calls)


def test_hub_requests_private_api_without_redirecting_admin_key_and_formats_long_logs():
    with patch('deploy.host_monitor.requests.get') as get:
        get.return_value.status_code = 200
        get.return_value.json.return_value = {'logs': [], 'next_cursor': 1}
        assert fetch_machine_logs({'ADMIN_API_KEY': 'private-key', 'CAREERHUB_API': 'http://100.1.2.3:8888'}, {}, True)['next_cursor'] == 1
        assert get.call_args.kwargs['allow_redirects'] is False
        assert get.call_args.kwargs['headers']['X-Admin-Key'] == 'private-key'
        get.return_value.status_code = 503
        assert fetch_machine_logs({'ADMIN_API_KEY': 'private-key'}, {}, True) is None
    rows = [{**row(i), 'message': '😀' * 500 + '<script>not markup</script>'} for i in range(12)]
    text = format_logs('VM', 'vm1', rows, automatic=True)
    assert len(text.encode('utf-16-le')) // 2 <= 3800


def test_bot_publishes_its_actual_username_and_logs_command(tmp_path):
    paths = [tmp_path / name for name in ('settings', 'state', 'channel', 'snapshot')]
    save_json(paths[0], {'chat_id': '11', 'bot_token': 'test-only'})
    stop, calls = threading.Event(), []
    def telegram(method, payload):
        calls.append((method, payload))
        if method == 'getMe': return {'ok': True, 'result': {'id': 22, 'username': 'actual_careerhub_bot'}}
        if method == 'getUpdates': stop.set(); return {'ok': True, 'result': []}
        return {'ok': True}
    bot = MonitorBot(*paths, lambda: {}, lambda: '', call=telegram)
    bot.run(stop)
    assert json.loads(paths[1].read_text())['bot_username'] == 'actual_careerhub_bot'
    commands = next(p['commands'] for method, p in calls if method == 'setMyCommands')
    assert any(c['command'] == 'logs' for c in commands)


def test_log_delivery_failure_does_not_interrupt_resource_snapshot(tmp_path, monkeypatch):
    for name in ('SETTINGS', 'STATE', 'CHANNEL', 'BOT_STATE', 'LOG_STATE'):
        monkeypatch.setattr(host_monitor, name, tmp_path / name)
    monkeypatch.setattr(host_monitor, 'METRICS', tmp_path / 'metrics')
    save_json(host_monitor.SETTINGS, {'chat_id': '11', 'bot_token': 'test-only'})
    sample = {'sampled_at': datetime.now(timezone.utc).isoformat(), 'environment': 'cluster-hub',
              'cpu_percent': 10, 'ram': {'available': 2**30, 'total': 2 * 2**30, 'used_percent': 50},
              'disks': [], 'docker': {'available': False}, 'public_web': {'configured': False}}
    with patch.object(host_monitor, 'private_env', return_value={}), patch.object(host_monitor, 'collect', return_value=sample), \
         patch.object(host_monitor, 'fetch_system', return_value={'crawl': {}, 'nodes': []}), \
         patch.object(MachineLogForwarder, 'tick', side_effect=RuntimeError('private exception text')), \
         patch.object(host_monitor, 'send_telegram') as send:
        host_monitor.forward_machine_logs(MachineLogForwarder(host_monitor.LOG_STATE, lambda p: None, lambda p: {}), once=True)
        host_monitor.main(once=True)
        send.assert_not_called()
    data = json.loads((host_monitor.METRICS / 'host.json').read_text())
    assert data['cpu_percent'] == 10 and data['telegram']['machine_logs_enabled'] is True
