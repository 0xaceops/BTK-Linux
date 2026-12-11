"""Read-only Telegram menu. Only owner or confirmed private-channel members may read metrics."""
import json
import re
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path

import requests
from .telegram_resources import SECTIONS, format_node, clip, clock
from .resource_alerts import POLICY_SUMMARY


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


POLICY_TEXT = ('Cảnh báo tài nguyên Ubuntu:\n'+POLICY_SUMMARY+'\n\n'
               'Máy Ubuntu mất tín hiệu từ 3 phút sẽ báo riêng theo tên máy. '
               'API hoặc web công khai lỗi kéo dài 1 phút sẽ báo khẩn cấp. '
               'Tài nguyên máy Windows thử nghiệm không gửi cảnh báo dung lượng vào kênh.\n\n'
               'Log máy: ERROR ưu tiên gửi ở vòng kiểm tra kế tiếp; INFO/WARN gộp theo đợt. '
               'Chọn Log từng máy để xem khi cần. Tiến độ crawl xem qua menu.')


class MonitorBot:
    def __init__(self, settings_path, state_path, channel_path, snapshot_path, crawl_loader, public_url_loader, call=None, log_loader=None, system_loader=None):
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
        self.system_loader = system_loader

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
        rows = [[{'text':'🖥 CPU','callback_data':'view:cpu'}, {'text':'🧠 RAM','callback_data':'view:ram'}],
                [{'text':'💾 Ổ đĩa','callback_data':'view:disks'}, {'text':'🌡 Nhiệt độ CPU','callback_data':'view:temperature'}],
                [{'text':'⚙️ Dịch vụ','callback_data':'view:services'}, {'text':'🔎 Tiến độ crawl','callback_data':'view:crawl'}],
                [{'text':'☁️ Các máy Ubuntu','callback_data':'view:nodes'}, {'text':'📋 Log từng máy','callback_data':'view:machine_logs'}],
                [{'text':'🚨 Chính sách khẩn cấp','callback_data':'view:alerts'}]]
        if section != 'menu':
            rows.append([{'text':'↻ Cập nhật mục này','callback_data':'view:'+section}])
        url=self.public_url_loader()
        if url:rows.append([{'text':'🌐 Mở website','url':url}])
        if user_id==self.owner():
            rows.append([{'text':'📣 Kết nối kênh riêng cho nhóm','callback_data':'view:channel'}])
        return {'inline_keyboard':rows}

    def nodes(self):
        if self.system_loader:
            try:
                system=self.system_loader()
                if not isinstance(system,dict) or not isinstance(system.get('nodes'),list):return None
                nodes=system['nodes']
            except Exception:return None
        else:
            nodes=load_json(self.snapshot_path).get('nodes',[])
        from .vm_monitoring import NODE_ID
        return [node for node in nodes if isinstance(node,dict) and NODE_ID.fullmatch(str(node.get('id','')))]

    def machine_picker(self, section, page=0):
        nodes=self.nodes();rows=[]
        title=SECTIONS[section]
        if nodes is None:
            text=f'{title} · Chọn máy Ubuntu\nKhông đọc được danh sách mới từ API nội bộ. Kiểm tra Web, kết nối và khóa admin của hub.'
        elif not nodes:
            text=f'{title} · Chọn máy Ubuntu\nChưa có máy được đăng ký. Cài agent Ubuntu trước.'
        else:
            page=min(page,(len(nodes)-1)//10)
            selected=nodes[page*10:(page+1)*10]
            for node in selected:
                callback='vm:'+node['id'] if section=='summary' else 'node:'+section+':'+node['id']
                rows.append([{'text':(node.get('name') or node['id'])[:45], 'callback_data':callback}])
            text=f'{title} · Chọn máy Ubuntu\nBấm đúng máy cần xem. Số liệu lấy từ máy đó, không dùng chỉ số máy hub.\nTrang {page+1}/{(len(nodes)+9)//10}.'
            pages=[]
            if page:pages.append({'text':'← Trang trước','callback_data':f'pick:{section}:{page-1}'})
            if (page+1)*10<len(nodes):pages.append({'text':'Trang sau →','callback_data':f'pick:{section}:{page+1}'})
            if pages:rows.append(pages)
        rows += [[{'text':'↻ Cập nhật danh sách','callback_data':f'pick:{section}:{page}'}],
                 [{'text':'☰ Menu chính','callback_data':'view:menu'}]]
        return text,{'inline_keyboard':rows}

    def log_picker(self):
        nodes=self.nodes()
        if nodes is None:
            text='Không đọc được danh sách máy mới từ API nội bộ. Kiểm tra Web và kết nối hub.'
        else:
            text='📋 Log từng máy Ubuntu\nChọn máy, rồi chọn INFO/WARN/ERROR. Nội dung được lấy lại khi bấm xem.' if nodes else 'Chưa có máy Ubuntu được đăng ký.'
        rows=[[{'text':(node.get('name') or node['id'])[:45],'callback_data':'ml:'+node['id']+':all:0'}] for node in (nodes or [])[:30]]
        rows += [[{'text':'↻ Cập nhật danh sách','callback_data':'view:machine_logs'}],[{'text':'☰ Menu chính','callback_data':'view:menu'}]]
        return text,{'inline_keyboard':rows}

    def show_view(self,user_id,section,message_id=None,page=0):
        if section in SECTIONS or section=='nodes':
            text,keyboard=self.machine_picker('summary' if section=='nodes' else section,page)
        elif section=='machine_logs':text,keyboard=self.log_picker()
        else:
            return self.send_panel(user_id,user_id,section,message_id=message_id)
        return self.send_panel(user_id,user_id,section,message_id=message_id,text=text,keyboard=keyboard)

    def send_panel(self, chat_id, user_id, section='menu', message_id=None, text=None, keyboard=None):
        payload = {'chat_id': chat_id, 'text': clip(text if text is not None else self.panel(section)),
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
        if section == 'machine_logs':return self.log_picker()[0]
        if section == 'nodes':return self.machine_picker('summary')[0]
        stamp = snapshot.get('sampled_at')
        try:
            dt = datetime.fromisoformat(stamp)
            stale = (datetime.now(timezone.utc) - dt).total_seconds() > 90
            display_time = dt.astimezone(timezone(timedelta(hours=7))).strftime('%H:%M:%S %d/%m/%Y')
        except (TypeError, ValueError):
            stale, display_time = True, 'chưa có mẫu'
        footer = '\n\nSố đo: ' + display_time + (' ⚠️ ĐÃ CŨ, không dùng làm số liệu hiện tại.' if stale else ' (UTC+7).')
        footer += '\nNguồn: ' + snapshot.get('display_name', 'máy thử nghiệm cục bộ')
        if section in SECTIONS:
            return self.machine_picker(section)[0]
        if section == 'crawl':
            try:crawl=self.crawl_loader()
            except Exception:crawl=None
            if not isinstance(crawl,dict) or not crawl:
                return '🔎 Không đọc được API tiến độ crawl. Kiểm tra Web/kết nối hub rồi bấm Cập nhật; chưa có số liệu mới.'
            labels={'running':'Đang crawl','completed':'Chu kỳ gần nhất đã hoàn tất','failed':'Chu kỳ gần nhất thất bại',
                    'unknown':'Chưa có chu kỳ được theo dõi'}
            count=lambda key: str(crawl[key]) if type(crawl.get(key)) is int else 'chưa rõ'
            lines=['🔎 '+labels.get(crawl.get('state'),'Trạng thái chưa xác định'),
                   f"Tin đang hiển thị: {count('active_jobs')} · Nguồn đang bật: {count('active_sources')}",
                   f"15 phút qua: {count('errors_15m')} lỗi, {count('warnings_15m')} cảnh báo."]
            if crawl.get('source'):lines.append('Nguồn gần nhất: '+str(crawl['source']))
            if 'processed' in crawl:lines.append(f"Đã xử lý {count('processed')}/{count('source_count')} nguồn trong chu kỳ.")
            if isinstance(crawl.get('totals'),dict):
                lines.append('Lượt đồng bộ: '+', '.join(f'{key}: {value}' for key,value in crawl['totals'].items()))
            stamp=crawl.get('finished_at') or crawl.get('updated_at') or crawl.get('started_at')
            lines.append('Cập nhật của crawler: '+clock(stamp)+' (UTC+7).')
            if crawl.get('state')=='running':
                try:
                    reported=datetime.fromisoformat(stamp)
                    age=(datetime.now(timezone.utc)-reported).total_seconds()
                    if age>180:lines.append(f'⚠️ Worker chưa ghi tiến độ mới {int(age//60)} phút; có thể đang đọc nguồn lâu hoặc bị gián đoạn.')
                except (TypeError,ValueError):
                    lines.append('Chưa có thời điểm cập nhật hợp lệ của worker.')
            lines.append('Kiểm tra API lúc: '+clock(datetime.now(timezone.utc).isoformat())+' (UTC+7).')
            lines.append('Bấm Cập nhật để đọc tiến độ mới; không tự tạo lượt crawl.')
            return '\n'.join(lines)
        if section == 'alerts':
            channel = self.channel()
            target = channel.get('title') or 'Tin nhắn riêng cho chủ bot (chưa kết nối kênh)'
            return POLICY_TEXT + '\n\nNơi nhận: ' + target + '\n\nHiện tại:\n' + ('\n'.join('• ' + a['message'] for a in snapshot.get('alerts', [])) or 'Chưa ghi nhận chỉ số vượt ngưỡng khẩn cấp trong mẫu hiện có.') + footer
        if section == 'channel':
            channel = self.channel()
            username=(self.identity or {}).get('username') or self.state.get('bot_username','')
            bot_label='@'+username if re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{4,31}',username) else 'bot đang trò chuyện'
            return ('📣 Kênh thông báo riêng\n' + ('Đã kết nối: ' + channel['title'] + '\n\n' if channel.get('title') else '') +
                    '1. Telegram → Soạn tin mới (hình cây bút) → New Channel → đặt tên → Private Channel.\n'
                    f'2. Tên kênh → Administrators → Add Admin → thêm {bot_label}, cho quyền Post Messages.\n'
                    '3. Bot sẽ gửi nút xác nhận kênh tại đây. Nếu đã thêm bot từ trước, chuyển tiếp một bài đăng từ kênh vào cuộc chat này.\n'
                    '4. Xác nhận đúng kênh, rồi gửi link mời riêng cho thành viên.\n\n'
                    'Kênh nhận cảnh báo tài nguyên và các đợt log máy. Thành viên trong kênh mở bot, gửi /start để xem số liệu hoặc log riêng khi cần; người ngoài không xem được.')
        return 'A6 CareerHub\nChọn CPU, RAM, Ổ đĩa hoặc Dịch vụ → chọn máy Ubuntu.\nTiến độ crawl và log được đọc lại khi bấm xem.'

    def machine_log_panel(self, node_id, level='all', before=0):
        from .telegram_machine_logs import format_logs
        nodes = self.nodes()
        node = next((n for n in (nodes or []) if n['id'] == node_id), None)
        keyboard = {'inline_keyboard': [[{'text': '☁️ Chọn máy khác', 'callback_data': 'view:machine_logs'}]]}
        if nodes is None:
            return 'Chưa đọc được danh sách máy mới từ API nội bộ. Kiểm tra kết nối hub.', keyboard
        if not node or node.get('enabled') is False:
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

    def vm_panel(self,node_id,section='summary'):
        keyboard={'inline_keyboard':[
            [{'text':'CPU','callback_data':f'node:cpu:{node_id}'},{'text':'RAM','callback_data':f'node:ram:{node_id}'},
             {'text':'Ổ đĩa','callback_data':f'node:disks:{node_id}'}],
            [{'text':'Dịch vụ','callback_data':f'node:services:{node_id}'},{'text':'Nhiệt độ CPU','callback_data':f'node:temperature:{node_id}'}],
            [{'text':'📋 Log máy này','callback_data':f'ml:{node_id}:all:0'}],
            [{'text':'↻ Cập nhật máy này','callback_data':f'node:{section}:{node_id}'}],
            [{'text':'☁️ Chọn máy khác','callback_data':f'pick:{section}:0'}],
            [{'text':'☰ Menu chính','callback_data':'view:menu'}]]}
        nodes=self.nodes()
        if nodes is None:
            return 'Không đọc được số liệu mới từ API nội bộ. Kiểm tra Web/kết nối hub rồi bấm Cập nhật máy này.',keyboard
        node=next((node for node in nodes if node['id']==node_id),None)
        if not node:return 'Máy chưa được đăng ký hoặc đã ngừng theo dõi.',keyboard
        text=format_node(node,section)
        text+='\nKiểm tra API lúc: '+clock(datetime.now(timezone.utc).isoformat())+' (UTC+7).'
        return text,keyboard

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
            machine = re.fullmatch(r'node:(summary|cpu|ram|disks|services|temperature|resources):([a-z0-9][a-z0-9_-]{0,31})',data)
            if machine:
                text,keyboard=self.vm_panel(machine[2],machine[1])
                return self.send_panel(user_id,user_id,machine[1],message_id=message.get('message_id'),text=text,keyboard=keyboard)
            picker = re.fullmatch(r'pick:(summary|cpu|ram|disks|services|temperature|resources):(\d{1,6})',data)
            if picker:
                return self.show_view(user_id,picker[1],message.get('message_id'),int(picker[2]))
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
            legacy={'cpu_ram':'resources','disk':'disks','progress':'crawl'}
            section=data.split(':',1)[1] if data.startswith('view:') else data
            section=legacy.get(section,section)
            if section not in ('menu','cpu','ram','temperature','resources','disks','crawl','services','alerts','channel','nodes','machine_logs'):
                return self.send_panel(user_id,user_id,message_id=message.get('message_id'),
                                       text='Nút này thuộc menu cũ hoặc không còn hợp lệ. Chọn mục bên dưới hoặc gửi /start để mở menu mới.')
            if section == 'channel':
                if user_id != self.owner():
                    return
                self.state['await_channel_until'] = time.time() + 1800
                save_json(self.state_path, self.state)
            return self.show_view(user_id,section,message.get('message_id'))
        origin = message.get('forward_origin', {})
        if user_id == self.owner() and origin.get('type') == 'channel' and self.state.get('await_channel_until', 0) > time.time():
            return self.offer_channel(origin['chat']['id'])
        command, _, argument = message.get('text', '').partition(' ')
        text = command.split('@', 1)[0]
        if text == '/logs' or (text == '/start' and argument.strip() == 'logs'):
            return self.show_view(user_id,'machine_logs')
        if text == '/start' and argument.strip().startswith('logs_'):
            from .vm_monitoring import NODE_ID
            node_id = argument.strip()[5:]
            if NODE_ID.fullmatch(node_id):
                panel, keyboard = self.machine_log_panel(node_id)
                return self.send_panel(user_id, user_id, 'machine_logs', text=panel, keyboard=keyboard)
            return
        if text in ('/start', '/menu', '/status', '/help'):
            return self.send_panel(user_id, user_id)
        commands={'/cpu':'cpu','/ram':'ram','/disks':'disks','/services':'services','/crawl':'crawl','/nodes':'nodes'}
        if text in commands:
            return self.show_view(user_id,commands[text])
        if text == '/channel' and user_id == self.owner():
            self.state['await_channel_until'] = time.time() + 1800
            save_json(self.state_path, self.state)
            return self.send_panel(user_id, user_id, 'channel')

    def process_updates(self, updates):
        for update in updates:
            update_id = update.get('update_id')
            if not isinstance(update_id, int) or isinstance(update_id, bool):
                continue
            if update_id < self.state.get('offset', 0):
                continue
            # Claim durably BEFORE sending anything. A successful Telegram reply
            # cannot be rolled back if a later disk write fails. Retrying that
            # update would flood the chat while the disk remains full.
            checkpoint = dict(self.state, offset=update_id + 1)
            save_json(self.state_path, checkpoint)
            self.state = checkpoint
            self.handle(update)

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
                    self.call('setMyCommands', {'commands': [{'command': 'start', 'description': 'Mở menu xem hệ thống'}, {'command': 'logs', 'description': 'Xem log từng máy Ubuntu'}, {'command': 'status', 'description': 'Chọn mục cần xem'}, {'command': 'help', 'description': 'Hướng dẫn sử dụng'}, {'command':'cpu','description':'Chọn máy xem CPU'}, {'command':'ram','description':'Chọn máy xem RAM'}, {'command':'disks','description':'Chọn máy xem ổ đĩa'}, {'command':'services','description':'Chọn máy xem Docker'}, {'command':'crawl','description':'Đọc tiến độ crawl mới nhất'}]})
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
                self.process_updates(result.get('result', []))
                save_json(self.state_path, self.state)
            except Exception as exc:
                # Never print exception text or a token-bearing request URL.
                error = f' errno={exc.errno}' if isinstance(exc, OSError) and exc.errno is not None else ''
                print(type(exc).__name__ + error, 'menu update failed (credentials hidden)', flush=True)
                time.sleep(5)
