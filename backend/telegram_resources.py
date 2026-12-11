"""Plain-text per-VM resource panels, independent of the hub's local counters."""
import math
from datetime import datetime,timezone,timedelta

SECTIONS={'summary':'Tổng quan','cpu':'CPU','ram':'RAM','disks':'Ổ đĩa',
          'services':'Dịch vụ Docker','temperature':'Nhiệt độ CPU','resources':'CPU & RAM'}
STATES={'online':'Đang gửi số liệu','stale':'Số liệu đã cũ','offline':'Mất tín hiệu',
        'awaiting':'Chờ agent','disabled':'Đã tắt','monitor_unavailable':'Không đọc được kho số liệu'}


def clock(value):
    try:
        stamp=datetime.fromisoformat(value)
        if stamp.tzinfo is None:return 'chưa có'
        return stamp.astimezone(timezone(timedelta(hours=7))).strftime('%H:%M:%S %d/%m/%Y')
    except (TypeError,ValueError):return 'chưa có'


def numeric(value):
    return isinstance(value,(float,int)) and not isinstance(value,bool) and math.isfinite(value)


def gib(value):
    return f'{value/2**30:.2f} GiB' if numeric(value) else 'chưa có'


def percent(value):
    return f'{value:g}%' if numeric(value) else 'chưa có'


def format_node(node,section):
    title=SECTIONS[section]
    lines=[f"{title} · {node.get('name') or node['id']} ({node['id']})",
           f"Thành viên: {node.get('owner') or 'Chưa gán'} · Vai trò: {node.get('role') or 'Chưa gán'}",
           'Trạng thái: '+STATES.get(node.get('status'),'Chưa rõ')]
    data=node.get('metrics')
    if not isinstance(data,dict) or node.get('status') in ('disabled','awaiting','monitor_unavailable'):
        return '\n'.join(lines+['Chưa có số liệu sử dụng được từ máy này. Kiểm tra máy và agent Ubuntu.'])
    if node.get('status')!='online':
        lines.append('⚠️ MẪU CUỐI ĐÃ CŨ — không phải số đo hiện tại.')
    if section=='summary':
        lines.append(f"Hệ điều hành: {data.get('os_name','Linux')} · {data.get('virtualization','chưa rõ')}")
    if section in ('summary','cpu','resources'):
        lines.append(f"CPU đang dùng: {percent(data.get('cpu_percent'))} · {data.get('logical_cpus','?')} vCPU")
    if section in ('summary','ram','resources'):
        ram=data.get('ram') or {};total=ram.get('total');available=ram.get('available')
        used=total-available if numeric(total) and numeric(available) else None
        lines.extend([f"RAM đang dùng: {gib(used)} / {gib(total)} ({percent(ram.get('used_percent'))})",
                      f"RAM còn sẵn dùng: {gib(available)}"])
    if section in ('summary','disks'):
        disks=data.get('disks') or []
        lines += [f"Ổ {disk.get('drive','?')}: còn {gib(disk.get('free'))} / {gib(disk.get('total'))} · dùng {percent(disk.get('used_percent'))}" for disk in disks[:12]]
        if not disks:lines.append('Chưa có số liệu ổ đĩa của máy này.')
        if len(disks)>12:lines.append('Hiện 12 phân vùng; xem đầy đủ trên Web.')
    if section in ('summary','temperature'):
        temperature=data.get('temperature') or {};sensors=temperature.get('sensors') or []
        sensors=[sensor for sensor in sensors if numeric(sensor.get('celsius'))]
        if sensors:
            lines.append(f"CPU cao nhất: {max(sensor['celsius'] for sensor in sensors):.1f} °C")
            if section=='temperature':
                lines += [f"• {sensor.get('sensor','CPU')}: {sensor['celsius']:.1f} °C" for sensor in sensors[:12]]
        else:
            lines.append('Nhiệt độ CPU: '+('Ubuntu không cung cấp cảm biến CPU.' if temperature.get('status')=='unsupported' else 'agent chưa gửi trường nhiệt độ.'))
            if section=='temperature':lines.append('Nhiệt độ CPU máy thật Windows được xem riêng trên Web.')
    if section in ('summary','services'):
        docker=data.get('docker') or {}
        if docker.get('available'):
            containers=docker.get('containers') or []
            lines.append('\nContainer Docker của máy này:')
            if docker.get('status')=='partial':lines.append('Một số container chưa có đủ số đo.')
            for row in containers[:8]:
                health='chưa có healthcheck' if row.get('health')=='none' else row.get('health','chưa rõ')
                lines.append(f"• {row.get('name','?')}: {row.get('state','?')} ({health})\n  CPU {percent(row.get('cpu_percent'))} · RAM {gib(row.get('memory_used'))} / {gib(row.get('memory_limit'))}")
            if not containers:lines.append('Không có container trong mẫu này.')
            if len(containers)<docker.get('total_containers',len(containers)):lines.append('Danh sách đã giới hạn; xem đầy đủ trên Web.')
            lines.append('CPU Docker 100% tương đương một vCPU; trạng thái running chưa bảo đảm ứng dụng hoạt động tốt.')
        else:
            labels={'not_configured':'Chưa cài bộ đọc Docker trên VM này.','stale':'Mẫu Docker đã cũ; kiểm tra timer.',
                    'unavailable':'Không đọc được Docker của VM này.'}
            lines.append('Docker: '+labels.get(docker.get('status','not_configured'),'Chưa có số liệu.'))
    lines.append('\nAgent đo: '+clock(data.get('sampled_at'))+' (UTC+7).')
    lines.append('Web nhận: '+clock(data.get('received_at'))+' (UTC+7).')
    if node.get('age_seconds') is not None:lines.append(f"Tuổi mẫu: {node['age_seconds']} giây. Agent thường gửi khoảng 15 giây/lần.")
    return '\n'.join(lines)


def clip(text,limit=3800):
    data=text.encode('utf-16-le')
    if len(data)//2<=limit:return text
    return data[:(limit-40)*2].decode('utf-16-le',errors='ignore')+'\n… Xem đầy đủ trên Web.'
