import json
from datetime import datetime, timezone
from unittest.mock import patch

from backend.monitor_alerts import AlertTracker
from backend.monitor_bot import MonitorBot, load_json, save_json
from deploy import host_monitor


def snapshot():
    return {'sampled_at': datetime.now(timezone.utc).isoformat(), 'cpu_percent': 10,
            'logical_cpus': 12, 'ram': {'available': 8 * 2**30, 'total': 24 * 2**30, 'used_percent': 66},
            'disks': [{'drive': 'C:', 'free': 30 * 2**30, 'total': 100 * 2**30, 'used_percent': 70}],
            'docker': {'available': True, 'containers': [{'service': 'api', 'state': 'running', 'health': '', 'cpu': '1%', 'memory': '100 MiB'}]}, 'alerts': []}


def crawl():
    return {'state': 'completed', 'active_jobs': 100, 'active_sources': 20, 'errors_15m': 99, 'warnings_15m': 99}


def make_bot(tmp_path):
    calls = []
    def call(method, payload):
        calls.append((method, payload))
        if method == 'getMe':
            return {'ok': True, 'result': {'id': 22}}
        if method == 'getChat':
            return {'ok': True, 'result': {'id': -1001, 'type': 'channel', 'title': 'A6 Test Private'}}
        if method == 'getChatMember':
            role = {11: {'status': 'creator'}, 22: {'status': 'administrator', 'can_post_messages': True}, 33: {'status': 'member'}}.get(payload['user_id'], {'status': 'left'})
            return {'ok': True, 'result': role}
        return {'ok': True, 'result': True}
    settings = tmp_path / 'settings.json'
    metrics = tmp_path / 'host.json'
    save_json(settings, {'chat_id': '11', 'bot_token': 'private-token'})
    save_json(metrics, snapshot())
    bot = MonitorBot(settings, tmp_path / 'bot-state.json', tmp_path / 'channel.json', metrics, crawl, lambda: 'https://example.com', call=call)
    return bot, calls


def message(user, text):
    return {'message': {'message_id': 1, 'chat': {'id': user, 'type': 'private'}, 'from': {'id': user}, 'text': text}}


def callback(user, data):
    return {'callback_query': {'id': 'callback1', 'from': {'id': user}, 'data': data,
                               'message': {'message_id': 1, 'chat': {'id': user, 'type': 'private'}}}}


def test_owner_menu_and_callbacks_edit_in_place(tmp_path):
    bot, calls = make_bot(tmp_path)
    bot.handle(message(11, '/start'))
    assert calls[-1][0] == 'sendMessage'
    assert len(calls[-1][1]['reply_markup']['inline_keyboard']) >= 4
    for section in ('resources', 'disks', 'crawl', 'services', 'alerts'):
        bot.handle(callback(11, 'view:' + section))
        assert calls[-1][0] == 'editMessageText'
        assert calls[-1][1]['message_id'] == 1
        assert 'private-token' not in calls[-1][1]['text']


def test_only_owner_or_current_channel_members_can_read(tmp_path):
    bot, calls = make_bot(tmp_path)
    bot.handle(message(33, '/start'))
    assert 'inline_keyboard' not in calls[-1][1].get('reply_markup', {})
    save_json(bot.channel_path, {'chat_id': -1001, 'title': 'Test'})
    bot.handle(message(33, '/start'))
    assert 'inline_keyboard' in calls[-1][1]['reply_markup']
    assert all(b.get('callback_data') != 'view:channel' for row in calls[-1][1]['reply_markup']['inline_keyboard'] for b in row)
    bot.handle(callback(44, 'view:resources'))
    assert calls[-1][0] == 'answerCallbackQuery'
    assert calls[-1][1]['show_alert'] is True


def test_channel_requires_owner_confirmation_and_rechecks_permissions(tmp_path):
    bot, calls = make_bot(tmp_path)
    bot.offer_channel(-1001)
    assert not bot.channel_path.exists()
    bot.handle(callback(33, 'bind:-1001'))
    assert not bot.channel_path.exists()
    bot.handle(callback(11, 'bind:-1001'))
    assert load_json(bot.channel_path)['chat_id'] == -1001
    assert any(method == 'sendMessage' and payload['chat_id'] == -1001 for method, payload in calls)


def test_cancelled_or_public_channel_cannot_bind(tmp_path):
    bot, calls = make_bot(tmp_path)
    bot.offer_channel(-1001)
    bot.handle(callback(11, 'cancel:channel'))
    bot.handle(callback(11, 'bind:-1001'))
    assert not bot.channel_path.exists()
    bot.override_call = lambda method, payload: {'ok': True, 'result': {'type': 'channel', 'username': 'public', 'title': 'Public'}}
    assert bot.verify_channel(-1001) is None


def test_emergency_requires_duration_and_sends_once_per_incident():
    tracker = AlertTracker(consecutive=1, cooldown=None, sustain_seconds={'CPU': 300})
    assert tracker.evaluate({'CPU': 'high'}, 0) == []
    assert tracker.evaluate({'CPU': 'high'}, 299) == []
    events = tracker.evaluate({'CPU': 'high'}, 300)
    assert events and not events[0]['recovery']
    tracker.acknowledge(events, 300)
    assert tracker.evaluate({'CPU': 'high'}, 86400) == []
    tracker.acknowledge(tracker.evaluate({'CPU': None}, 86401), 86401)
    assert tracker.evaluate({'CPU': 'high'}, 86402) == []
    assert tracker.evaluate({'CPU': 'high'}, 86702)


def test_crawl_errors_and_completed_cycle_never_push(tmp_path, monkeypatch):
    for name, file in [('SETTINGS', 'settings.json'), ('STATE', 'state.json'), ('CHANNEL', 'channel.json'), ('BOT_STATE', 'bot-state.json')]:
        monkeypatch.setattr(host_monitor, name, tmp_path / file)
    monkeypatch.setattr(host_monitor, 'METRICS', tmp_path / 'metrics')
    save_json(host_monitor.SETTINGS, {'chat_id': '11', 'bot_token': 'private-token'})
    with patch.object(host_monitor, 'private_env', return_value={}), patch.object(host_monitor, 'collect', return_value=snapshot()), patch.object(host_monitor, 'fetch_system', return_value={'crawl': {**crawl(), 'state': 'failed'}, 'nodes': []}), patch.object(host_monitor, 'send_telegram') as send:
        host_monitor.main(once=True)
        send.assert_not_called()
    data = load_json(host_monitor.METRICS / 'host.json')
    assert data['telegram']['policy'] == 'emergency_only'
    assert data['alerts'] == []


def test_public_tunnel_outage_is_an_emergency_even_when_containers_running():
    data = snapshot()
    data['public_web'] = {'configured': True, 'available': False}
    conditions = host_monitor.alert_conditions(data, crawl())
    assert conditions['Web công khai']
    assert conditions['API'] is None
    assert conditions['Dịch vụ api'] is None


def test_vm_picker_keeps_each_guest_separate_from_test_host(tmp_path):
    bot, calls = make_bot(tmp_path)
    data = snapshot()
    data['nodes'] = [{'id': 'vm-a', 'name': 'Ubuntu of A', 'owner': 'A', 'role': 'crawler', 'status': 'awaiting', 'metrics': None}]
    save_json(bot.snapshot_path, data)
    bot.handle(callback(11, 'view:nodes'))
    assert any(button.get('callback_data') == 'vm:vm-a' for row in calls[-1][1]['reply_markup']['inline_keyboard'] for button in row)
    bot.handle(callback(11, 'vm:vm-a'))
    assert 'Ubuntu of A' in calls[-1][1]['text']
    assert 'CPU: 10' not in calls[-1][1]['text']
