"""Shared filtering for the protected log viewer and CSV export."""
from sqlalchemy import case, func, or_, select
from .local_time import local_log_window, as_utc, VN_TZ
from .models import AuditLog

LEVELS = {'INFO':'Thông tin', 'WARN':'Cảnh báo', 'ERROR':'Lỗi'}
CATEGORIES = {
    'access_required':'Quyền truy cập / CAPTCHA', 'rate_limited':'Giới hạn tốc độ',
    'tls':'Kết nối TLS / SSL', 'expired_job':'Tin hết hạn tuyển', 'broken_link':'Liên kết lỗi',
    'network':'Mạng / thời gian chờ', 'job_age':'Ngày đăng / tin quá cũ',
    'parser':'Bộ đọc dữ liệu', 'metadata':'Dữ liệu nguồn / cấu trúc', 'content':'Cần kiểm tra JD',
    'system':'Hệ thống / tài nguyên', 'other':'Khác',
}
PATTERNS = {
    'access_required':('needs_source_access','sourceaccessrequired','http 401','http 403','đăng nhập','captcha','xác nhận bạn không phải robot','robots.txt'),
    'rate_limited':('http 429','too many requests','giới hạn tốc độ'),
    'tls':('ssl','tls','certificate','handshake'),
    'expired_job':('[job_expired]','tin đã hết hạn tuyển','tin tuyển dụng đã hết hạn','job has expired','closed job'),
    'broken_link':('http 404','http 410','soft error','job not found','không tồn tại'),
    'network':('timeout','timed out','connectionerror','connection failed','không kết nối','thời gian chờ','lỗi mạng'),
    'job_age':('30 ngày','ngày đăng gốc','source_date_too_old','missing_source_date','future_source_date'),
    'metadata':('[missing_jobposting]','[title_mismatch]','[invalid_deadline]'),
    'parser':('unboundlocalerror','attributeerror','keyerror','typeerror','nameerror','indexerror','importerror','jsondecodeerror','parseerror','dtdforbidden','entitiesforbidden','api đổi cấu trúc','lỗi xử lý'),
    'content':('jobposting','jd công khai hợp lệ','job title absent','không phải html','không có nội dung','no recognized detail'),
    'system':('cpu','ram','ổ đĩa','docker','unhealthy','mất tín hiệu'),
}


def category_expression():
    return case(*[(or_(*(AuditLog.msg.ilike('%'+word+'%') for word in words)), key)
                  for key,words in PATTERNS.items()], else_='other')


def filtered_logs(args):
    level = args.get('level','all').upper()
    if level == 'WARNING': level = 'WARN'
    if level not in (*LEVELS, 'ALL'): raise ValueError('Mức độ log không hợp lệ')
    category = args.get('category','all')
    if category not in (*CATEGORIES, 'all'): raise ValueError('Loại cảnh báo không hợp lệ')
    preset = args.get('preset','all')
    if preset not in ('all','today','3days','7days',''): raise ValueError('Khoảng thời gian không hợp lệ')
    try:
        start,end = local_log_window(args.get('date'),preset)
    except ValueError:
        raise ValueError('Ngày lọc không hợp lệ') from None
    query = select(AuditLog)
    if level != 'ALL': query = query.where(AuditLog.level==level)
    if category != 'all': query = query.where(category_expression()==category)
    source = args.get('source','all')[:100]
    if source and source != 'all': query = query.where(AuditLog.source==source)
    q = args.get('q','')[:200].strip()
    if q: query = query.where(AuditLog.msg.ilike('%'+q+'%'))
    if start: query = query.where(AuditLog.time>=start, AuditLog.time<end)
    return query


def log_page(db,args):
    from .data_audit import log_inventory
    query = filtered_logs(args)
    try:
        page,limit = int(args.get('page',1)),int(args.get('limit',100))
    except (TypeError,ValueError): raise ValueError('Trang hoặc số dòng không hợp lệ') from None
    if not 1<=page<=1000000 or not 1<=limit<=500:
        raise ValueError('Trang hoặc số dòng không hợp lệ (tối đa 500 dòng/trang)')
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.execute(query.add_columns(category_expression().label('category'))
        .order_by(AuditLog.time.desc(),AuditLog.id.desc()).offset((page-1)*limit).limit(limit)).all()
    return {'total':total,'page':page,'limit':limit,'pages':(total+limit-1)//limit,'storage':log_inventory(db),
        'timezone':'UTC+07:00','levels':LEVELS,'categories':CATEGORIES,
        'sources':db.scalars(select(AuditLog.source).distinct().order_by(AuditLog.source)).all(),
        'logs':[{'id':row.id,'time':as_utc(row.time).astimezone(VN_TZ).isoformat(),
                 'source':row.source,'level':row.level,'msg':row.msg,'category':category}
                for row,category in rows]}


def csv_cell(value):
    text = str(value)
    return "'"+text if text.lstrip().startswith(('=','+','-','@')) or text.startswith(('\t','\r','\n')) else text
