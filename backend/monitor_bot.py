"""Read-only Telegram menu. Only owner or confirmed private-channel members may read metrics."""
import json
import re
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path

import requests


def telegram_request(settings, method, payload=None, timeout=12):
    try:
        response = requests.post('https://api.telegram.org/bot' + settings['bot_token'] + '/' + method,
                                 json=payload or {}, timeout=timeout)
        return response.json()
    except (requests.RequestException, ValueError, KeyError):
        return {'ok': False, 'description': 'Telegram temporarily unavailable (credentials hidden)'}


def load_json(path):
    try:
        return json.loads(Path(path).read_text(encoding='utf-8-sig'))
    except (ValueError, OSError):
        return {}


def save_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
    for attempt in range(5):
        try:
            temp.replace(path)
            return
        except PermissionError:
            if attempt == 4:
                raise
            time.sleep(.1)


POLICY_TEXT = ('Cảnh báo tài nguyên khi khẩn cấp:\n'
               '• CPU ≥ 95% liên tục 5 phút.\n'
               '• RAM ≥ 95% hoặc còn dưới 500 MiB liên tục 2 phút.\n'
               '• Ổ đĩa ≥ 98%, hoặc phân vùng từ 10 GiB còn dưới 2 GiB, liên tục 1 phút.\n'
               '• Docker/API/dịch vụ dừng, unhealthy hoặc web công khai không truy cập được liên tục 1 phút.\n\n'
               'Mỗi sự cố gửi một lần, không nhắc lại định kỳ. Sự cố phục hồi rồi tái diễn mới báo lại. '
               'Không tự gửi tiến độ crawl hay tin phục hồi. '
               'Máy Ubuntu mất tín hiệu từ 3 phút sẽ báo riêng theo tên máy. Ngưỡng CPU/RAM/ổ đĩa áp dụng cho máy Ubuntu đã kết nối; tài nguyên Windows đang thử nghiệm không gửi cảnh báo dung lượng vào kênh.\n\n'
               'Log máy: ERROR ưu tiên gửi ở vòng kiểm tra kế tiếp; INFO/WARN gộp khoảng mỗi phút theo máy, gửi không rung/chuông. '
               'Khi nhiều log hoặc mạng chậm, các đợt còn lại tiếp tục từ mốc đã lưu. Chọn Log từng máy để xem ngay.')


class MonitorBot:
    def __init__(self, settings_path, state_path, channel_path, snapshot_path, crawl_loader, public_url_loader, call=None, log_loader=None):
        self.settings_path = settings_path
        self.state_path = state_path
        self.channel_path = channel_path
        self.snapshot_path = snapshot_path
        self.crawl_loader = crawl_loader
        self.public_url_loader = public_url_loader
        self.state = load_json(state_path)
        self.identity = None
        self.override_call = call
        self.log_loader = log_loader

    def call(self, method, payload=None, timeout=12):
        if self.override_call:
            return self.override_call(method, payload or {})
        return telegram_request(load_json(self.settings_path), method, payload, timeout)

    def owner(self):
        return int(load_json(self.settings_path).get('owner_id') or load_json(self.settings_path).get('chat_id') or 0)

    def channel(self):
        return load_json(self.channel_path)

    def allowed(self, user_id):
        if user_id == self.owner():
            return True
        channel = self.channel()
        if not channel.get('chat_id'):
            return False
        member = self.call('getChatMember', {'chat_id': channel['chat_id'], 'user_id': user_id})
        return bool(member.get('ok') and member.get('result', {}).get('status') in ('creator', 'administrator', 'member'))

    def keyboard(self, user_id, section='menu'):
        local_label = 'Hub' if load_json(self.snapshot_path).get('environment') == 'cluster-hub' else 'Máy thử'
        rows = [[{'text': '☁️ Các máy Ubuntu', 'callback_data': 'view:nodes'}],
                [{'text': '📋 Log từng máy', 'callback_data': 'view:machine_logs'}],
                [{'text': '🧪 ' + local_label + ': CPU & RAM', 'callback_data': 'view:resources'}, {'text': '🧪 ' + local_label + ': Ổ đĩa', 'callback_data': 'view:disks'}],
                [{'text': '🔎 Tiến độ crawl', 'callback_data': 'view:crawl'}, {'text': '⚙️ Dịch vụ', 'callback_data': 'view:services'}],
                [{'text': '🚨 Chính sách khẩn cấp', 'callback_data': 'view:alerts'}]]
        if section in ('nodes', 'machine_logs'):
            prefix = 'ml:' if section == 'machine_logs' else 'vm:'
            suffix = ':all:0' if section == 'machine_logs' else ''
            rows = [[{'text': (n['name'] or n['id'])[:45], 'callback_data': prefix + n['id'] + suffix}] for n in load_json(self.snapshot_path).get('nodes', [])] + rows
        if section != 'menu':
            rows.append([{'text': '↻ Cập nhật mục này', 'callback_data': 'view:' + section}])
        url = self.public_url_loader()
        if url:
            rows.append([{'text': '🌐 Mở website', 'url': url}])
        if user_id == self.owner():
            rows.append([{'text': '📣 Kết nối kênh riêng cho nhóm', 'callback_data': 'view:channel'}])
        return {'inline_keyboard': rows}

    def send_panel(self, chat_id, user_id, section='menu', message_id=None, text=None, keyboard=None):
        payload = {'chat_id': chat_id, 'text': (text or self.panel(section))[:4000],
                   'link_preview_options': {'is_disabled': True},
                   'reply_markup': keyboard or self.keyboard(user_id, section)}
        if message_id:
            payload['message_id'] = message_id
            result = self.call('editMessageText', payload)
            # Repeated clicks may have exactly the same current data.
            if result.get('ok') or 'message is not modified' in result.get('description', '').lower():
                self.record_response(result, section)
                return result
        result = self.call('sendMessage', {key: value for key, value in payload.items() if key != 'message_id'})
        self.record_response(result, section)
        return result

    def record_response(self, result, section):
        self.state['last_response'] = {'success': bool(result.get('ok') or 'message is not modified' in result.get('description', '').lower()),
                                       'section': section, 'at': datetime.now(timezone.utc).isoformat()}
        save_json(self.state_path, self.state)

    def panel(self, section):
        snapshot = load_json(self.snapshot_path)
        if section == 'machine_logs':
            return ('📋 Log từng máy Ubuntu\nChọn máy để xem log INFO, WARN và ERROR trong 3 ngày gần nhất. '
                    'Có lọc mức độ và xem log cũ hơn. Log nguồn tuyển dụng vẫn nằm ở mục Nhật ký trên web.'
                    if snapshot.get('nodes') else 'Chưa có máy Ubuntu được đăng ký. Cài agent trước để thu log máy.')
        if section == 'nodes':
            nodes = snapshot.get('nodes', [])
            if not nodes:
                return '☁️ Các máy Ubuntu\nChưa có máy được đăng ký. Sẽ hiện riêng từng máy khi cài agent trong Ubuntu của thành viên. Số liệu Windows hiện tại chỉ là thử nghiệm.'
            names = {'online': 'đang gửi số liệu', 'stale': 'số liệu đã cũ', 'offline': 'mất tín hiệu', 'awaiting': 'chờ agent kết nối', 'disabled': 'tạm tắt', 'monitor_unavailable': 'chưa đọc được bộ lưu số liệu'}
            return '☁️ Các máy Ubuntu\nChọn tên máy bên dưới để xem CPU, RAM, ổ đĩa và container Docker của đúng máy đó.\n\n' + '\n'.join(f"• {n['name'] or n['id']} · {n['owner'] or 'chưa gán thành viên'} · {names.get(n['status'], n['status'])}" for n in nodes)
        stamp = snapshot.get('sampled_at')
        try:
            dt = datetime.fromisoformat(stamp)
            stale = (datetime.now(timezone.utc) - dt).total_seconds() > 90
            display_time = dt.astimezone(timezone(timedelta(hours=7))).strftime('%H:%M:%S %d/%m/%Y')
        except (TypeError, ValueError):
            stale, display_time = True, 'chưa có mẫu'
        footer = '\n\nSố đo: ' + display_time + (' ⚠️ ĐÃ CŨ, không dùng làm số liệu hiện tại.' if stale else ' (UTC+7).')
        footer += '\nNguồn: ' + snapshot.get('display_name', 'máy thử nghiệm cục bộ')
        gib = lambda value: f'{value / 2**30:.2f} GiB'
        if section == 'resources':
            ram = snapshot.get('ram')
            if not ram:
                return 'Chưa có số liệu CPU/RAM.' + footer
            return f"🖥 CPU: {snapshot['cpu_percent']}% · {snapshot['logical_cpus']} luồng\nRAM còn sẵn dùng: {gib(ram['available'])} / {gib(ram['total'])}\nRAM đang dùng: {ram['used_percent']}%" + footer
        if section == 'disks':
            return '💾 Dung lượng ổ đĩa\n' + '\n'.join(f"• {d['drive']} còn {gib(d['free'])} / {gib(d['total'])} · dùng {d['used_percent']}%" for d in snapshot.get('disks', [])) + footer
        if section == 'services':
            if snapshot.get('environment') == 'cluster-hub':
                return '⚙️ Dịch vụ Docker theo từng VM\nChọn Các máy Ubuntu → tên máy để xem trạng thái, CPU và RAM của các container trên máy đó. Không dùng danh sách container của hub thay cho máy khác.'
            docker = snapshot.get('docker', {})
            public = snapshot.get('public_web', {})
            web_status = '\n🌐 Web công khai: ' + ('truy cập được' if public.get('available') else 'không truy cập được') if public.get('configured') else '\nWeb công khai chưa cấu hình.'
            if not docker.get('available'):
                return '⚠️ Chưa đọc được Docker.' + footer
            return '⚙️ Các dịch vụ\n' + '\n'.join(f"• {s['service']}: {s['state']}" + (f" ({s['health']})" if s.get('health') else '') + f"\n   CPU {s.get('cpu') or '—'} · RAM {s.get('memory') or '—'}" for s in docker.get('containers', [])) + '\nĐang chạy là trạng thái container; healthcheck được ghi riêng.' + web_status + footer
        if section == 'crawl':
            crawl = self.crawl_loader()
            if not crawl:
                return 'Không đọc được API tiến độ crawl.'
            label = {'running': 'Đang crawl', 'completed': 'Đã hoàn tất chu kỳ', 'failed': 'Chu kỳ thất bại', 'unknown': 'Chưa có chu kỳ được theo dõi'}
            lines = ['🔎 ' + label.get(crawl['state'], crawl['state']),
                     f"Tin đang hiển thị: {crawl['active_jobs']} · Nguồn đang bật: {crawl['active_sources']}",
                     f"15 phút qua: {crawl['errors_15m']} lỗi, {crawl['warnings_15m']} cảnh báo."]
            if crawl.get('source'):
                lines.append(f"Đang đọc: {crawl['source']}\nĐã xử lý: {crawl.get('processed', 0)} nguồn (tối đa {crawl.get('source_count', 0)}; theo quota).")
            if crawl.get('totals'):
                lines.append('Lượt đồng bộ theo loại nguồn: ' + ', '.join(f'{k}: {v}' for k, v in crawl['totals'].items()))
            return '\n'.join(lines) + '\n\nBấm Cập nhật mục này để lấy tiến độ mới.'
        if section == 'alerts':
            channel = self.channel()
            target = channel.get('title') or 'Tin nhắn riêng cho chủ bot (chưa kết nối kênh)'
            return POLICY_TEXT + '\n\nNơi nhận: ' + target + '\n\nHiện tại:\n' + ('\n'.join('• ' + a['message'] for a in snapshot.get('alerts', [])) or 'Chưa ghi nhận chỉ số vượt ngưỡng khẩn cấp trong mẫu hiện có.') + footer
        if section == 'channel':
            channel = self.channel()
            return ('📣 Kênh thông báo riêng\n' + ('Đã kết nối: ' + channel['title'] + '\n\n' if channel.get('title') else '') +
                    '1. Telegram → Soạn tin mới (hình cây bút) → New Channel → đặt tên → Private Channel.\n'
                    '2. Tên kênh → Administrators → Add Admin → thêm @truongtulongbot, cho quyền Post Messages.\n'
                    '3. Bot sẽ gửi nút xác nhận kênh tại đây. Nếu đã thêm bot từ trước, chuyển tiếp một bài đăng từ kênh vào cuộc chat này.\n'
                    '4. Xác nhận đúng kênh, rồi gửi link mời riêng cho thành viên.\n\n'
                    'Kênh nhận cảnh báo tài nguyên và các đợt log máy. Thành viên trong kênh mở bot, gửi /start để xem số liệu hoặc log riêng khi cần; người ngoài không xem được.')
        return 'A6 CareerHub\nChọn Các máy Ubuntu để xem tài nguyên hoặc Log từng máy để xem hoạt động.\n\nLog thường gửi theo đợt; ERROR và cảnh báo khẩn cấp được ưu tiên. Các số liệu và tiến độ khác xem theo menu.'

    def machine_log_panel(self, node_id, level='all', before=0):
        from .telegram_machine_logs import format_logs
        node = next((n for n in load_json(self.snapshot_path).get('nodes', []) if n['id'] == node_id), None)
        keyboard = {'inline_keyboard': [[{'text': '☁️ Chọn máy khác', 'callback_data': 'view:machine_logs'}]]}
        if not node:
            return 'Máy chưa được đăng ký hoặc đã ngừng theo dõi.', keyboard
        rows = []
        if self.log_loader:
            params = {'node_id': node_id, 'days': '3', 'cursor': '1', 'before_id': before, 'limit': 8}
            if level != 'all':
                params['level'] = level
            data = self.log_loader(params)
        else:
            data = None
        if data is None:
            text = 'Chưa đọc được log từ API nội bộ. Kiểm tra Web, kết nối và khóa admin của hub.'
        else:
            rows = data.get('logs', [])
            text = format_logs(node.get('name') or node_id, node_id, rows) if rows else 'Chưa có log khớp bộ lọc trong 3 ngày gần nhất. Kiểm tra agent trên máy này.'
        buttons = [[{'text': ('✓ ' if level == value else '') + label, 'callback_data': f'ml:{node_id}:{value}:0'}
                    for value, label in (('all', 'Tất cả'), ('INFO', 'INFO'), ('WARN', 'WARN'), ('ERROR', 'ERROR'))]]
        buttons.append([{'text': '↻ Mới nhất', 'callback_data': f'ml:{node_id}:{level}:0'}])
        if data and data.get('next_before_id'):
            buttons[-1].append({'text': 'Cũ hơn →', 'callback_data': f"ml:{node_id}:{level}:{data['next_before_id']}"})
        keyboard['inline_keyboard'] = buttons + keyboard['inline_keyboard']
        url = self.public_url_loader()
        if url:
            keyboard['inline_keyboard'].append([{'text': '🌐 Xem đầy đủ trên web', 'url': url.rstrip('/') + '/admin/machine-logs?node_id=' + node_id}])
        return text, keyboard

    def vm_panel(self, node_id):
        nodes = load_json(self.snapshot_path).get('nodes', [])
        node = next((n for n in nodes if n['id'] == node_id), None)
        keyboard = {'inline_keyboard': [[{'text': '📋 Log máy này', 'callback_data': f'ml:{node_id}:all:0'}], [{'text': '↻ Cập nhật máy này', 'callback_data': 'vm:' + node_id}], [{'text': '☁️ Danh sách máy Ubuntu', 'callback_data': 'view:nodes'}]]}
        if not node:
            return 'Máy chưa được đăng ký hoặc đã ngừng theo dõi.', keyboard
        states = {'online': 'Đang gửi số liệu', 'stale': 'Số liệu đã cũ', 'offline': 'Mất tín hiệu', 'awaiting': 'Chờ agent kết nối', 'disabled': 'Tạm tắt', 'monitor_unavailable': 'Chưa đọc được bộ lưu số liệu'}
        lines = [f"☁️ {node['name'] or node_id} ({node_id})", f"Thành viên: {node['owner'] or 'Chưa gán'} · Vai trò: {node['role'] or 'Chưa gán'}", 'Trạng thái: ' + states.get(node['status'], node['status'])]
        data = node.get('metrics')
        if data:
            gib = lambda value: f'{value / 2**30:.2f} GiB'
            lines += [f"Hệ điều hành: {data['os_name']} · {data['virtualization']}",
                      f"CPU đang dùng: {data['cpu_percent']}% · {data['logical_cpus']} vCPU",
                      f"RAM còn sẵn dùng: {gib(data['ram']['available'])} / {gib(data['ram']['total'])} ({data['ram']['used_percent']}% đang dùng)"]
            lines += [f"Ổ {d['drive']}: còn {gib(d['free'])} / {gib(d['total'])}" for d in data['disks']]
            temperatures = data.get('temperature', {}).get('sensors', [])
            if temperatures:
                lines.append(f"Nhiệt độ CPU cao nhất: {max(r['celsius'] for r in temperatures):.1f} °C")
            else:
                lines.append('Nhiệt độ CPU: không có cảm biến / agent chưa cập nhật.')
            docker = data.get('docker', {})
            if docker.get('available'):
                lines.append('\nContainer Docker:')
                if docker.get('status') == 'partial':
                    lines.append('⚠️ Một số container chưa đo được CPU/RAM.')
                for row in docker.get('containers', [])[:8]:
                    cpu = str(row['cpu_percent']) + '%' if row.get('cpu_percent') is not None else '—'
                    ram = (gib(row['memory_used']) + ' / ' + gib(row['memory_limit'])) if row.get('memory_used') is not None else '—'
                    health = 'chưa có healthcheck' if row['health'] == 'none' else row['health']
                    lines.append(f"• {row['name']}: {row['state']} ({health})\n  CPU {cpu} · RAM {ram}")
                if not docker.get('containers'):
                    lines.append('Không có container trên máy này.')
                if docker.get('total_containers', 0) > 8:
                    lines.append('Đang hiện 8/' + str(docker['total_containers']) + ' container; xem thêm trên Web.')
                lines.append('CPU Docker 100% tương đương một vCPU.')
            else:
                status = docker.get('status', 'not_configured')
                lines.append('Docker: ' + {'not_configured': 'chưa cài bộ đọc trên VM này.', 'stale': 'mẫu Docker đã cũ; kiểm tra timer.', 'unavailable': 'chưa đọc được Docker trên VM này.'}.get(status, 'chưa có số liệu.'))
            lines.append(f"Nhận số liệu cách đây: {node['age_seconds']} giây.")
            if node['status'] != 'online':
                lines.append('⚠️ Đây là mẫu cuối cùng đã nhận, không phải số đo hiện tại.')
        else:
            lines.append('Chưa có số liệu thật. Cài agent trực tiếp trong máy Ubuntu; chưa hiển thị CPU/RAM giả.')
        return '\n'.join(lines), keyboard

    def verify_channel(self, chat_id):
        info = self.call('getChat', {'chat_id': chat_id})
        chat = info.get('result', {})
        if not info.get('ok') or chat.get('type') != 'channel' or chat.get('username'):
            return None
        identity = self.identity or self.call('getMe').get('result', {})
        if not identity.get('id'):
            return None
        bot = self.call('getChatMember', {'chat_id': chat_id, 'user_id': identity['id']})
        owner = self.call('getChatMember', {'chat_id': chat_id, 'user_id': self.owner()})
        if (not bot.get('ok') or bot.get('result', {}).get('status') != 'administrator'
                or not bot['result'].get('can_post_messages') or not owner.get('ok')
                or owner.get('result', {}).get('status') not in ('creator', 'administrator')):
            return None
        return chat

    def offer_channel(self, chat_id):
        channel = self.verify_channel(chat_id)
        if not channel:
            return self.send_panel(self.owner(), self.owner(), 'channel', text='Chưa xác minh được kênh riêng. Bạn và bot cần là quản trị viên; bot cần quyền Post Messages.\n\n' + self.panel('channel'))
        self.state['candidate'] = {'chat_id': chat_id, 'title': channel['title'], 'expires': time.time() + 1800}
        save_json(self.state_path, self.state)
        return self.send_panel(self.owner(), self.owner(), text='Kết nối kênh riêng “' + channel['title'] + '”?\n\nSau khi xác nhận, cảnh báo tài nguyên và các đợt log máy sẽ gửi vào kênh này thay cho tin riêng. Thành viên kênh được dùng menu xem số liệu và log.',
                               keyboard={'inline_keyboard': [[{'text': '✅ Kết nối kênh này', 'callback_data': 'bind:' + str(chat_id)}], [{'text': 'Hủy', 'callback_data': 'cancel:channel'}]]})

    def handle(self, update):
        event = update.get('my_chat_member')
        if event:
            if event.get('from', {}).get('id') == self.owner() and event.get('chat', {}).get('type') == 'channel' and event.get('new_chat_member', {}).get('status') == 'administrator':
                self.offer_channel(event['chat']['id'])
            return
        callback = update.get('callback_query')
        message = callback.get('message', {}) if callback else update.get('message', {})
        user = callback.get('from', {}) if callback else message.get('from', {})
        user_id = user.get('id')
        if not user_id or message.get('chat', {}).get('type') != 'private':
            if callback:
                self.call('answerCallbackQuery', {'callback_query_id': callback['id'], 'text': 'Mở cuộc chat riêng với bot để dùng menu.'})
            return
        if not self.allowed(user_id):
            if callback:
                self.call('answerCallbackQuery', {'callback_query_id': callback['id'], 'text': 'Bạn cần tham gia kênh riêng của nhóm.', 'show_alert': True})
            elif message.get('text', '').startswith(('/start', '/status', '/help')):
                self.call('sendMessage', {'chat_id': user_id, 'text': 'Bot dành cho thành viên kênh riêng A6 CareerHub. Nhờ quản trị viên gửi link mời, tham gia kênh rồi gửi /start lại.'})
            return
        if callback:
            self.call('answerCallbackQuery', {'callback_query_id': callback['id']})
            data = callback.get('data', '')
            if data.startswith('ml:'):
                match = re.fullmatch(r'ml:([a-z0-9][a-z0-9_-]{0,31}):(all|INFO|WARN|ERROR):(\d{1,19})', data)
                if match and int(match[3]) <= 2**63 - 1:
                    text, keyboard = self.machine_log_panel(match[1], match[2], int(match[3]))
                    return self.send_panel(user_id, user_id, 'machine_logs', message_id=message.get('message_id'), text=text, keyboard=keyboard)
                return
            if data.startswith('vm:'):
                from .vm_monitoring import NODE_ID
                node_id = data.split(':', 1)[1]
                if NODE_ID.fullmatch(node_id):
                    text, keyboard = self.vm_panel(node_id)
                    return self.send_panel(user_id, user_id, 'nodes', message_id=message.get('message_id'), text=text, keyboard=keyboard)
                return
            if data == 'cancel:channel' and user_id == self.owner():
                self.state.pop('candidate', None)
                self.state.pop('await_channel_until', None)
                save_json(self.state_path, self.state)
                return self.send_panel(user_id, user_id, message_id=message.get('message_id'))
            if data.startswith('bind:') and user_id == self.owner():
                candidate = self.state.get('candidate', {})
                try:
                    chat_id = int(data.split(':', 1)[1])
                except ValueError:
                    return
                if candidate.get('chat_id') != chat_id or candidate.get('expires', 0) < time.time():
                    return self.send_panel(user_id, user_id, 'channel', text='Lựa chọn kênh đã hết hạn. Chuyển tiếp lại bài đăng để chọn đúng kênh.')
                channel = self.verify_channel(chat_id)
                if not channel:
                    return self.send_panel(user_id, user_id, 'channel', text='Không còn đủ quyền kết nối kênh. Kiểm tra quyền quản trị viên của bot và bạn.')
                result = self.call('sendMessage', {'chat_id': chat_id, 'text': 'A6 CareerHub đã kết nối kênh thông báo. Cảnh báo tài nguyên gửi khi khẩn cấp; log máy INFO/WARN gửi theo đợt, ERROR được ưu tiên. Thành viên mở bot /start → Log từng máy để xem chi tiết.'})
                if not result.get('ok'):
                    return self.send_panel(user_id, user_id, 'channel', text='Chưa gửi được tin xác nhận vào kênh, chưa đổi nơi nhận cảnh báo.')
                save_json(self.channel_path, {'chat_id': chat_id, 'title': channel['title'], 'connected_at': datetime.now(timezone.utc).isoformat()})
                self.state.pop('candidate', None)
                save_json(self.state_path, self.state)
                return self.send_panel(user_id, user_id, 'channel', message_id=message.get('message_id'))
            section = data.split(':', 1)[1] if data.startswith('view:') else 'menu'
            if section not in ('menu', 'resources', 'disks', 'crawl', 'services', 'alerts', 'channel', 'nodes', 'machine_logs'):
                return
            if section == 'channel':
                if user_id != self.owner():
                    return
                self.state['await_channel_until'] = time.time() + 1800
                save_json(self.state_path, self.state)
            return self.send_panel(user_id, user_id, section, message_id=message.get('message_id'))
        origin = message.get('forward_origin', {})
        if user_id == self.owner() and origin.get('type') == 'channel' and self.state.get('await_channel_until', 0) > time.time():
            return self.offer_channel(origin['chat']['id'])
        command, _, argument = message.get('text', '').partition(' ')
        text = command.split('@', 1)[0]
        if text == '/logs' or (text == '/start' and argument.strip() == 'logs'):
            return self.send_panel(user_id, user_id, 'machine_logs')
        if text == '/start' and argument.strip().startswith('logs_'):
            from .vm_monitoring import NODE_ID
            node_id = argument.strip()[5:]
            if NODE_ID.fullmatch(node_id):
                panel, keyboard = self.machine_log_panel(node_id)
                return self.send_panel(user_id, user_id, 'machine_logs', text=panel, keyboard=keyboard)
            return
        if text in ('/start', '/menu', '/status', '/help'):
            return self.send_panel(user_id, user_id)
        if text == '/channel' and user_id == self.owner():
            self.state['await_channel_until'] = time.time() + 1800
            save_json(self.state_path, self.state)
            return self.send_panel(user_id, user_id, 'channel')

    def run(self, stop=None):
        setup = False
        while stop is None or not stop.is_set():
            try:
                if not load_json(self.settings_path).get('bot_token'):
                    time.sleep(2)
                    continue
                if not setup:
                    identity = self.call('getMe')
                    if not identity.get('ok'):
                        time.sleep(5)
                        continue
                    self.identity = identity['result']
                    username = self.identity.get('username', '')
                    if re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{4,31}', username):
                        self.state['bot_username'] = username
                        save_json(self.state_path, self.state)
                    self.call('setMyCommands', {'commands': [{'command': 'start', 'description': 'Mở menu xem hệ thống'}, {'command': 'logs', 'description': 'Xem log từng máy Ubuntu'}, {'command': 'status', 'description': 'Chọn mục cần xem'}, {'command': 'help', 'description': 'Hướng dẫn sử dụng'}]})
                    setup = True
                result = self.call('getUpdates', {'offset': self.state.get('offset'), 'timeout': 20,
                                                  'allowed_updates': ['message', 'callback_query', 'my_chat_member']}, timeout=25)
                if not result.get('ok'):
                    self.state['poll_status'] = 'unavailable'
                    self.state['poll_error_code'] = result.get('error_code')
                    save_json(self.state_path, self.state)
                    time.sleep(5)
                    continue
                self.state['poll_status'] = 'ready'
                self.state.pop('poll_error_code',None)
                self.state['last_poll_at'] = datetime.now(timezone.utc).isoformat()
                for update in result.get('result', []):
                    self.handle(update)
                    self.state['offset'] = update['update_id'] + 1
                    save_json(self.state_path, self.state)
                save_json(self.state_path, self.state)
            except Exception as exc:
                # Never print exception text or a token-bearing request URL.
                print(type(exc).__name__, 'menu update failed (credentials hidden)', flush=True)
                time.sleep(5)
