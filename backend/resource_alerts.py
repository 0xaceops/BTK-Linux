"""Two-stage resource rules for registered Ubuntu VMs, no external dependencies."""
GIB=2**30
MIB=2**20
POLICY_SUMMARY=(
    'CPU: WARN từ 85% trong 5 phút; CRITICAL từ 95% trong 5 phút.\n'
    'RAM: WARN từ 85% hoặc còn dưới 1 GiB trong 3 phút; '
    'CRITICAL từ 95% hoặc còn dưới 500 MiB trong 2 phút.\n'
    'Ổ đĩa: WARN từ 90% hoặc còn dưới 5 GiB trong 2 phút; '
    'CRITICAL từ 98% hoặc còn dưới 2 GiB trong 1 phút. '
    'Ngưỡng GiB cho ổ đĩa chỉ áp dụng phân vùng từ 10 GiB.\n'
    'Chỉ dùng mẫu Ubuntu đang kết nối. Mỗi sự cố báo một lần/mức; '
    'tăng từ WARN lên CRITICAL sẽ báo thêm. Không tự nhắc lại hoặc gửi tin phục hồi.'
)


def rule(message,level='critical',seconds=60):
    return {'message':message,'level':level,'seconds':seconds}


def cpu_rule(label,data):
    value=data['cpu_percent']
    if value<85:return None
    level='critical' if value>=95 else 'warning'
    return rule(f'{label}: CPU {value:g}% liên tục ít nhất 5 phút. Kiểm tra tiến trình/container đang dùng CPU.',level,300)


def ram_rule(label,ram):
    available=ram['available'];used=ram['used_percent']
    if used>=95 or available<500*MIB:level,seconds,minutes='critical',120,2
    elif used>=85 or available<GIB:level,seconds,minutes='warning',180,3
    else:return None
    return rule(f'{label}: RAM dùng {used:g}%, còn {available/GIB:.2f} GiB / {ram["total"]/GIB:.2f} GiB '
                f'liên tục ít nhất {minutes} phút. Kiểm tra bộ nhớ tiến trình/container và dung lượng RAM cấp cho VM.',level,seconds)


def disk_rule(label,disk):
    total=disk['total'];free=disk['free'];used=disk['used_percent']
    if used>=98 or (total>=10*GIB and free<2*GIB):level,seconds,minutes='critical',60,1
    elif used>=90 or (total>=10*GIB and free<5*GIB):level,seconds,minutes='warning',120,2
    else:return None
    return rule(f'{label}: ổ {disk["drive"]} còn {free/GIB:.2f} GiB / {total/GIB:.2f} GiB '
                f'({used:g}% dùng), liên tục ít nhất {minutes} phút. Kiểm tra dung lượng log, dữ liệu và bản sao lưu trước khi dọn.',level,seconds)


def alert_batches(events,max_units=3500):
    """Bound Telegram text and return exactly which events may be acknowledged."""
    from .telegram_resources import clip
    if not 512<=max_units<=3800:raise ValueError('Telegram alert batch limit must be 512–3800 UTF-16 units')
    for level,title,icon in (('critical','A6 CareerHub — KHẨN CẤP','🚨'),('warning','A6 CareerHub — CẢNH BÁO TÀI NGUYÊN','⚠️')):
        batch=[];parts=[]
        def body(values):
            return title+'\n\n'+'\n\n'.join(values)+'\n\nMở bot /start → chọn mục và máy để kiểm tra.'
        for event in events:
            if event.get('severity','critical')!=level:continue
            line=icon+' ['+('CRITICAL' if level=='critical' else 'WARN')+'] '+clip(event['message'],min(2800,max_units-256))
            if parts and len(body(parts+[line]).encode('utf-16-le'))//2>max_units:
                yield body(parts),batch
                batch=[];parts=[]
            parts.append(line);batch.append(event)
        if batch:yield body(parts),batch
