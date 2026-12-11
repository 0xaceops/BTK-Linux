"""A6 CareerHub gateway."""
import csv
import hmac
import io
import json
import os
import time
import secrets

import requests
import redis
from datetime import datetime, timezone, timedelta
from flask import Flask, Response, jsonify, redirect, render_template, request, session, url_for
from sqlalchemy import cast, Date, distinct, select, func
from werkzeug.middleware.proxy_fix import ProxyFix

from backend.ai_engine import extract_text, match
from backend.crawlers import ALLOWED_TYPES, safe_public_url
from backend.db import Session
from backend.models import AuditLog, Job, Source
from backend.seed import seed
from backend.services import add_log, job_dict, query_jobs, trends
from backend.job_freshness import recent_jobs_clause, publication_issue, publication_window

app = Flask(__name__)
configured_secret = os.getenv('SECRET_KEY', '')
app.secret_key = configured_secret if configured_secret and configured_secret not in ('a6-careerhub-admin-secret-2026','replace-with-a-long-random-session-secret') else secrets.token_hex(32)
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE='Lax',
                  SESSION_COOKIE_SECURE=os.getenv('PUBLIC_HTTPS','0') == '1')
if os.getenv("TRUST_PROXY", "0") == "1":
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)
app.config["MAX_CONTENT_LENGTH"] = 5_100_000
cache = redis.Redis.from_url(os.environ["REDIS_URL"], socket_connect_timeout=0.2, socket_timeout=0.2) if os.getenv("REDIS_URL") else None


@app.before_request
def rate_limit():
    if cache is None or not (request.path.startswith("/api/") or request.path == '/admin/login'):
        return None
    bucket = int(time.time() // 60)
    key = f"rate:{request.remote_addr}:{bucket}"
    if ((request.path.startswith('/api/system/nodes/') and request.path.endswith(('/metrics', '/events')))
            or (request.path.startswith('/api/system/windows-hosts/') and request.path.endswith('/temperature'))):
        key = f"rate:agent:{request.remote_addr}:{request.path}:{bucket}"
    try:
        count = cache.incr(key)
        if count == 1:
            cache.expire(key, 90)
        if count > 120:
            return error("Quá nhiều yêu cầu, vui lòng thử lại sau", 429)
    except redis.RedisError:
        pass
    return None


def error(message, status=400):
    return jsonify({"success": False, "message": message}), status


def is_admin():
    if session.get("is_admin"):
        return True
    key = os.getenv("ADMIN_API_KEY", "")
    supplied = request.headers.get("X-Admin-Key", "")
    return bool(key and supplied and hmac.compare_digest(key, supplied))


def require_admin():
    return None if is_admin() else error("Cần đăng nhập quản trị hợp lệ", 401)


ADMIN_PAGES = {
    'overview': ('/admin', 'Tổng quan', 'Tình trạng dữ liệu và các việc cần theo dõi.'),
    'sources': ('/admin/sources', 'Nguồn tuyển dụng', 'Thu thập và kiểm tra kết quả từng nguồn.'),
    'news': ('/admin/news', 'Tin tức', 'Nguồn RSS thị trường việc làm, cập nhật mỗi giờ.'),
    'monitoring': ('/admin/monitoring', 'Giám sát', 'Máy Ubuntu, container và nhiệt độ CPU máy thật Windows.'),
    'machine_logs': ('/admin/machine-logs', 'Log máy Ubuntu', 'Hoạt động dịch vụ và container · thời gian UTC+7.'),
    'moderation': ('/admin/moderation', 'Kiểm duyệt', 'Kiểm tra các tin có dấu hiệu rủi ro.'),
    'import': ('/admin/import', 'Nhập tin', 'Xác minh và lưu nội dung tuyển dụng được cung cấp.'),
    'logs': ('/admin/logs', 'Nhật ký', 'Lọc sự kiện theo mức độ, nguồn và thời gian UTC+7.'),
    'notifications': ('/admin/notifications', 'Thông báo', 'Kết nối Telegram và xem chính sách cảnh báo.'),
}


def render_admin_page(section):
    if not session.get('is_admin'):
        return redirect('/admin/login')
    _, title, description = ADMIN_PAGES[section]
    return render_template('admin.html' if section == 'overview' else
                           'admin_logs.html' if section == 'logs' else f'admin/{section}.html',
                           admin_page=section, admin_title=title, admin_description=description,
                           admin_navigation=ADMIN_PAGES)


@app.get('/admin')
@app.get('/admin/sources')
@app.get('/admin/news')
@app.get('/admin/monitoring')
@app.get('/admin/machine-logs')
@app.get('/admin/moderation')
@app.get('/admin/import')
@app.get('/admin/notifications')
def admin_page():
    section = next(key for key, value in ADMIN_PAGES.items() if value[0] == request.path)
    return render_admin_page(section)


@app.get('/admin/logs')
def admin_logs_page():
    return render_admin_page('logs')


@app.after_request
def protect_admin_cache(response):
    if (request.path.startswith('/admin') or request.path.startswith('/api/admin/') or request.path=='/api/match-cv'
            or request.path in ('/api/logs','/api/export-logs') or request.path.startswith('/api/system/machine-logs')
            or (request.path == '/api/jobs' and (request.args.get('include_flagged') == '1' or request.args.get('flagged_only') == '1'))):
        response.headers['Cache-Control'] = 'private, no-store'
        response.headers['X-Content-Type-Options'] = 'nosniff'
    return response


@app.get("/admin/login")
def admin_login_page():
    if session.get("is_admin"):
        return redirect("/admin")
    return render_template("admin_login.html")


@app.post("/admin/login")
def admin_login_action():
    data = request.get_json(silent=True) or request.form or {}
    username = (data.get("username") or "").strip()
    password = (data.get("password") or "").strip()
    admin_key = os.getenv("ADMIN_API_KEY", "")
    if admin_key in ('', 'a6-admin-2026', 'a6-admin-secret-key-2026', 'replace-with-a-long-random-secret'):
        return error('Chưa cấu hình mật khẩu quản trị riêng',503)
    if username == "admin" and admin_key and hmac.compare_digest(password, admin_key):
        session.clear()
        session["is_admin"] = True
        session["admin_user"] = "admin"
        return jsonify({"success": True, "redirect": "/admin"}) if request.is_json else redirect("/admin")

    return error("Tài khoản hoặc mật khẩu quản trị không chính xác", 401)


@app.route("/admin/logout", methods=["GET", "POST"])
def admin_logout():
    session.clear()
    return redirect("/admin/login")


def source_dict(s):
    return {"id": s.id, "name": s.name, "type": s.type, "url": s.url, "status": s.status,
            "total_crawled": s.total_crawled,
            "created_at": s.created_at.isoformat() if s.created_at else None,
            "last_crawled_at": s.last_crawled_at.isoformat() if s.last_crawled_at else None,
            "last_attempt_at": s.last_attempt_at.isoformat() if s.last_attempt_at else None,
            "last_success_at": s.last_success_at.isoformat() if s.last_success_at else None,
            "next_retry_at": s.next_retry_at.isoformat() if s.next_retry_at else None,
            "last_result": s.last_result, "last_error": s.last_error,
            "last_synced": s.last_synced, "failure_count": s.failure_count}


@app.get("/")
def index():
    return render_template("index.html")


@app.get('/news')
def news_page():
    return render_template('news.html')


@app.get('/api/news')
def get_news():
    from backend.news import list_news
    try:
        with Session() as db:
            return jsonify(list_news(db, request.args))
    except ValueError as exc:
        return error(str(exc))


@app.get('/api/news/notifications')
def get_news_notifications():
    from backend.news import notifications
    try:
        with Session() as db:
            response = jsonify(notifications(db, request.args.get('after_id')))
        response.headers['Cache-Control'] = 'no-store'
        return response
    except ValueError as exc:
        return error(str(exc))


@app.get('/api/admin/news/sources')
def get_news_sources():
    denied = require_admin()
    if denied:
        return denied
    from backend.news import news_sources
    with Session() as db:
        return jsonify(success=True, sources=news_sources(db))


@app.post('/api/admin/news/crawl')
def trigger_news_crawl():
    denied = require_admin()
    if denied:
        return denied
    from backend.tasks import run_news_crawl
    try:
        task = run_news_crawl.delay()
    except Exception:
        return error('Hàng đợi tin tức chưa sẵn sàng', 503)
    return jsonify(success=True, task_id=task.id), 202


@app.post('/api/admin/news/sources/<int:source_id>/toggle')
def toggle_news_source(source_id):
    denied = require_admin()
    if denied:
        return denied
    from backend.models import NewsSource
    with Session.begin() as db:
        source = db.get(NewsSource, source_id)
        if not source:
            return error('Không tìm thấy nguồn tin tức', 404)
        source.status = 'paused' if source.status == 'active' else 'active'
        add_log(db, 'Tin tức', 'INFO', f'{source.publisher} · {source.name}: {source.status}')
        return jsonify(success=True, status=source.status)


@app.get("/health")
def health():
    return jsonify({"status": "ok"})


@app.get('/api/system/status')
def system_status():
    denied = require_admin()
    if denied:
        return denied
    from backend.monitoring import read_host_snapshot, read_crawl_status
    recent = datetime.now(timezone.utc) - timedelta(minutes=15)
    with Session() as db:
        crawl = read_crawl_status(cache)
        crawl.update({
            'active_jobs': db.scalar(select(func.count(Job.id)).where(Job.is_active.is_(True), Job.is_flagged.is_(False), recent_jobs_clause())),
            'active_sources': db.scalar(select(func.count(Source.id)).where(Source.status == 'active')),
            'errors_15m': db.scalar(select(func.count(AuditLog.id)).where(AuditLog.time >= recent, AuditLog.level == 'ERROR')),
            'warnings_15m': db.scalar(select(func.count(AuditLog.id)).where(AuditLog.time >= recent, AuditLog.level == 'WARN')),
            'latest_source_sync': db.scalar(select(func.max(Source.last_crawled_at))),
        })
        if crawl['latest_source_sync']:
            crawl['latest_source_sync'] = crawl['latest_source_sync'].isoformat()
    from backend.vm_monitoring import list_nodes
    from backend.windows_hosts import list_hosts
    response = jsonify({'host': read_host_snapshot(), 'crawl': crawl, 'nodes': list_nodes(cache), 'windows_hosts':list_hosts(cache)})
    response.headers['Cache-Control'] = 'no-store'
    return response


@app.get('/api/system/nodes')
def vm_nodes():
    denied = require_admin()
    if denied:
        return denied
    from backend.vm_monitoring import list_nodes
    response = jsonify({'nodes': list_nodes(cache)})
    response.headers['Cache-Control'] = 'no-store'
    return response


@app.post('/api/system/nodes/<node_id>/metrics')
def ingest_vm_metrics(node_id):
    from backend.vm_monitoring import NODE_ID, authenticate_node, store_metrics
    if not NODE_ID.fullmatch(node_id) or not authenticate_node(node_id, request.headers.get('X-Monitor-Key', '')):
        return error('Khóa agent hoặc máy chưa được đăng ký', 401)
    if request.content_length is None or request.content_length > 32768:
        return error('Gói số liệu vượt giới hạn 32 KiB', 413)
    if cache is None:
        return error('Dịch vụ lưu số liệu chưa sẵn sàng', 503)
    try:
        store_metrics(cache, node_id, request.get_json(silent=True))
    except ValueError as exc:
        return error(str(exc), 422)
    except redis.RedisError:
        return error('Dịch vụ lưu số liệu chưa sẵn sàng', 503)
    return jsonify({'success': True}), 202


@app.get('/api/system/windows-hosts')
def windows_hosts():
    denied=require_admin()
    if denied:return denied
    from backend.windows_hosts import list_hosts
    response=jsonify({'hosts':list_hosts(cache)})
    response.headers['Cache-Control']='private, no-store'
    return response


@app.post('/api/system/windows-hosts/<host_id>/temperature')
def windows_host_temperature(host_id):
    from backend.windows_hosts import authenticate,store
    from backend.vm_monitoring import NODE_ID
    if not NODE_ID.fullmatch(host_id) or not authenticate(host_id,request.headers.get('X-Host-Key','')):
        return error('Khóa máy Windows hoặc đăng ký không hợp lệ',401)
    if request.content_length is None or request.content_length>16384:
        return error('Gói nhiệt độ vượt giới hạn 16 KiB',413)
    if cache is None:
        return error('Dịch vụ lưu số liệu chưa sẵn sàng',503)
    try:
        store(cache,host_id,request.get_json(silent=True))
    except ValueError as exc:
        return error(str(exc),422)
    except redis.RedisError:
        return error('Dịch vụ lưu số liệu chưa sẵn sàng',503)
    return jsonify({'success':True}),202


@app.post('/api/system/nodes/<node_id>/events')
def ingest_vm_events(node_id):
    from backend.vm_monitoring import NODE_ID, authenticate_node
    from backend.machine_logs import store_events
    if not NODE_ID.fullmatch(node_id) or not authenticate_node(node_id, request.headers.get('X-Monitor-Key', '')):
        return error('Khóa agent hoặc máy chưa được đăng ký', 401)
    if request.content_length is None or request.content_length > 131072:
        return error('Gói log vượt giới hạn 128 KiB', 413)
    try:
        with Session() as db:
            added = store_events(db, node_id, request.get_json(silent=True))
    except ValueError as exc:
        return error(str(exc), 422)
    return jsonify({'success': True, 'inserted': added}), 202


@app.get('/api/system/machine-logs')
def read_vm_events():
    denied = require_admin()
    if denied:
        return denied
    from backend.machine_logs import query_events
    try:
        with Session() as db:
            result = query_events(db, request.args)
    except ValueError as exc:
        return error(str(exc), 422)
    return jsonify(result)


@app.get('/api/system/machine-logs/feed')
def vm_event_feed():
    denied = require_admin()
    if denied:
        return denied
    from backend.machine_logs import event_feed
    try:
        with Session() as db:
            result = event_feed(db, request.args)
    except ValueError as exc:
        return error(str(exc), 422)
    return jsonify(result)


@app.get("/api/jobs")
def get_jobs():
    try:
        if request.args.get('flagged_only') == '1' and not is_admin():
            return error('Cần đăng nhập quản trị hợp lệ', 401)
        private_requested = request.args.get('include_flagged') == '1' or request.args.get('flagged_only') == '1'
        cache_key = "jobs:recent-v1:" + publication_window()[0].isoformat() + ':' + request.query_string.decode("utf-8", "replace")
        if cache is not None and not private_requested:
            try:
                cached = cache.get(cache_key)
                if cached:
                    return Response(cached, mimetype="application/json")
            except redis.RedisError:
                pass
        with Session() as db:
            result = query_jobs(db, request.args, admin=is_admin() and private_requested)
        encoded = json.dumps(result, ensure_ascii=False)
        if cache is not None and not private_requested:
            try:
                cache.setex(cache_key, 15, encoded)
            except redis.RedisError:
                pass
        return Response(encoded, mimetype="application/json")
    except ValueError:
        return error("page hoặc limit không hợp lệ")


@app.get("/api/job/<int:job_id>")
def get_job_detail(job_id):
    with Session() as db:
        job = db.get(Job, job_id)
        if not job or not job.is_active or publication_issue(job.published_at) or (job.is_flagged and not is_admin()):
            return error("Không tìm thấy công việc", 404)
        return jsonify({"success": True, "job": job_dict(job)})


@app.get("/api/market/trends")
def market_trends():
    market = request.args.get('market','vietnam')
    if market not in ('vietnam','international','unknown','all'): return error('Phạm vi thị trường không hợp lệ')
    try:
        days = int(request.args.get('days', '30'))
        if days not in (1, 7, 30): raise ValueError
    except ValueError:
        return error('Chỉ hỗ trợ so sánh 1, 7 hoặc 30 ngày', 422)
    with Session() as db:
        return jsonify(trends(db, market, days))


@app.get("/api/provinces")
def provinces():
    with Session() as db:
        names = db.scalars(select(distinct(Job.province)).where(Job.is_active.is_(True), Job.is_flagged.is_(False), recent_jobs_clause()).order_by(Job.province)).all()
        import re
        from backend.crawlers import normalize_province
        common = ['Hà Nội', 'TP. Hồ Chí Minh', 'Đà Nẵng', 'Hải Phòng', 'Cần Thơ', 'Toàn quốc / Remote']
        names = [normalize_province(n) for n in names if n and n.casefold() not in ('not available', 'n/a', 'none', 'chưa xác định') and not re.match(r'^(quận|huyện|phường|xã|thị xã)\b', n, re.I)]
        return jsonify({"provinces": list(dict.fromkeys(common + names))})


@app.get('/api/industries')
def industries_list():
    from backend.industries import INDUSTRIES
    return jsonify({'industries': [{'id': key, 'name': name} for key, name in INDUSTRIES.items()]})


@app.post("/api/match-cv")
def match_cv():
    data=request.get_json(silent=True) or {}
    if not isinstance(data,dict):return error('Nội dung CV không hợp lệ',422)
    cv_text = data.get('cv_text') or ''
    if not isinstance(cv_text,str):return error('Nội dung CV phải là văn bản',422)
    if "file" in request.files:
        file = request.files["file"]
        try:
            cv_text = extract_text(file.filename or "", file.read())
        except ValueError as exc:
            return error(str(exc))
    if not cv_text.strip():
        return error("Vui lòng tải CV PDF/DOCX hoặc nhập nội dung CV")
    with Session() as db:
        jobs = [job_dict(j) for j in db.scalars(select(Job).where(Job.is_active.is_(True), Job.is_flagged.is_(False), Job.is_demo.is_(False), recent_jobs_clause()).order_by(Job.published_at.desc(),Job.id.desc())).all()]
    result=match(cv_text,jobs,use_embeddings=False)
    service_url = os.getenv("AI_SERVICE_URL")
    if service_url and result['candidate_job_ids']:
        try:
            allowed=set(result['candidate_job_ids'])
            candidates=[{'id':j['id'],'title':j['title'],'description':j.get('description','')[:6000],
                         'requirements':j.get('requirements') or []} for j in jobs if j['id'] in allowed]
            response = requests.post(service_url.rstrip('/')+'/similarities',json={'cv_text':cv_text[:30000],'jobs':candidates},timeout=(2,25),allow_redirects=False)
            if response.status_code==200:
                import math
                remote=response.json()
                rows=remote.get('scores',[]) if isinstance(remote,dict) else []
                scores={row['id']:float(row['similarity']) for row in rows[:40]
                        if isinstance(row,dict) and type(row.get('id')) is int and row['id'] in allowed
                        and type(row.get('similarity')) in (int,float) and 0<=row['similarity']<=1 and math.isfinite(row['similarity'])} if isinstance(rows,list) else {}
                if scores:result=match(cv_text,jobs,use_embeddings=False,semantic_scores=scores)
        except (requests.RequestException, ValueError):
            pass
    result.pop('candidate_job_ids',None)
    return jsonify(result)


@app.post('/api/career-assistant')
def career_assistant():
    if request.content_length and request.content_length > 8192:
        return error('Yêu cầu chat vượt quá giới hạn', 413)
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        return error('Nội dung yêu cầu chat không hợp lệ', 422)
    message = data.get('message')
    if not isinstance(message, str) or not message.strip():
        return error('Vui lòng nhập câu hỏi', 422)
    if len(message) > 500:
        return error('Câu hỏi tối đa 500 ký tự', 422)
    if cache is not None:
        try:
            bucket = int(time.time() // 60)
            key = f"career-assistant:{request.remote_addr}:{bucket}"
            count = cache.incr(key)
            if count == 1:
                cache.expire(key, 90)
            if count > 12:
                return error('Bạn gửi hơi nhanh. Vui lòng thử lại sau một phút.', 429)
        except redis.RedisError:
            pass
    from backend.career_assistant import reply
    with Session() as db:
        result = reply(db, message, context=data.get('context'))
    return jsonify({'success': True, **result})


@app.route("/api/sources", methods=["GET", "POST"])
def sources():
    denied = require_admin()
    if denied:
        return denied
    with Session.begin() as db:
        if request.method == "GET":
            from backend.source_health import source_key, unique_sources
            all_sources = db.scalars(select(Source).order_by(Source.id)).all()
            keepers = {source_key(s.url):s.id for s in unique_sources([s for s in all_sources if s.status=='active'])}
            rows = []
            for source in all_sources:
                row = source_dict(source)
                canonical = keepers.get(source_key(source.url))
                row['duplicate_of'] = canonical if canonical and canonical != source.id else None
                rows.append(row)
            return jsonify({"sources": rows})
        data = request.get_json(silent=True) or {}
        name = str(data.get("name") or "").strip()[:255]
        kind = str(data.get("type") or "").strip()
        url = str(data.get("url") or "").strip()
        if not name or kind not in ALLOWED_TYPES or len(url) > 2000 or not safe_public_url(url):
            return error("Tên, loại hoặc URL HTTPS công khai không hợp lệ")
        if db.scalar(select(Source.id).where(Source.url == url)):
            return error("Nguồn này đã tồn tại", 409)
        source = Source(name=name, type=kind, url=url)
        db.add(source)
        db.flush()
        add_log(db, "Admin", "INFO", f"Đã thêm nguồn {name}")
        return jsonify({"success": True, "source": source_dict(source)}), 201


@app.post("/api/sources/toggle")
def toggle_source():
    denied = require_admin()
    if denied:
        return denied
    data = request.get_json(silent=True) or {}
    with Session.begin() as db:
        source = db.get(Source, data.get("id")) if isinstance(data.get("id"), int) else None
        if not source:
            return error("Không tìm thấy nguồn", 404)
        source.status = "paused" if source.status == "active" else "active"
        add_log(db, "Admin", "INFO", f"Nguồn {source.name}: {source.status}")
        return jsonify({"success": True, "new_status": source.status})


@app.get('/api/admin/logs')
@app.get("/api/logs")
def get_logs():
    denied = require_admin()
    if denied:
        return denied
    from backend.audit_logs import log_page
    try:
        with Session() as db:
            return jsonify(log_page(db,request.args))
    except ValueError as exc:
        return error(str(exc))


@app.post('/api/sources/recheck')
def recheck_source():
    denied = require_admin()
    if denied: return denied
    source_id = (request.get_json(silent=True) or {}).get('id')
    if not isinstance(source_id, int): return error('ID nguồn không hợp lệ')
    with Session() as db:
        source = db.get(Source, source_id)
        if not source or source.status != 'active': return error('Nguồn không tồn tại hoặc đang tạm dừng', 404)
    from backend.tasks import check_source
    task = check_source.delay(source_id)
    return jsonify({'success': True, 'task_id': task.id}), 202


@app.post("/api/crawl/trigger")
def trigger_crawl():
    denied = require_admin()
    if denied:
        return denied
    from backend.tasks import run_crawl
    task = run_crawl.delay()
    with Session.begin() as db:
        add_log(db, "Admin", "INFO", f"Đã đưa chu kỳ cào vào hàng đợi: {task.id}")
    return jsonify({"success": True, "task_id": task.id}), 202


@app.post("/api/jobs/moderate")
def moderate_job():
    denied = require_admin()
    if denied:
        return denied
    data = request.get_json(silent=True) or {}
    if data.get("action") not in ("approve", "ban"):
        return error("Thao tác không hợp lệ")
    with Session.begin() as db:
        job = db.get(Job, data.get("id")) if isinstance(data.get("id"), int) else None
        if not job:
            return error("Không tìm thấy công việc", 404)
        job.is_flagged = False if data["action"] == "approve" else job.is_flagged
        job.is_active = False if data["action"] == "ban" else job.is_active
        add_log(db, "Admin", "INFO", f"{data['action']} tin #{job.id}")
        return jsonify({"success": True})


@app.post('/api/jobs/import')
def import_job_post():
    denied = require_admin()
    if denied: return denied
    data = request.get_json(silent=True) or {}
    with Session.begin() as db:
        source = db.get(Source,data.get('source_id')) if isinstance(data.get('source_id'),int) else None
        if not source: return error('Chọn nguồn dữ liệu đã cấu hình')
        from backend.manual_import import import_supplied_post
        try:
            digest = import_supplied_post(db,source,data)
        except (ValueError,requests.RequestException) as exc:
            return error(str(exc),422)
        job = db.scalar(select(Job).where(Job.content_hash==digest))
        add_log(db,'Admin','INFO',f'Nhập nội dung được cung cấp từ {source.name}, xác minh JD doanh nghiệp cho tin #{job.id}')
        result = {'success':True,'job':job_dict(job)}
    if cache is not None:
        try:
            for key in cache.scan_iter('jobs:*'): cache.delete(key)
        except redis.RedisError: pass
    return jsonify(result),201


@app.get('/api/admin/logs/export')
@app.get("/api/export-logs")
def export_logs():
    denied = require_admin()
    if denied:
        return denied
    from backend.audit_logs import filtered_logs, category_expression, CATEGORIES, csv_cell
    try:
        query = filtered_logs(request.args)
    except ValueError as exc:
        return error(str(exc))
    with Session() as db:
        output = io.StringIO()
        writer = csv.writer(output)
        from backend.local_time import as_utc, VN_TZ
        writer.writerow(["ID", "Thời gian (UTC+07:00)", "Nguồn", "Cấp độ", "Loại cảnh báo", "Nội dung"])
        for row,category in db.execute(query.add_columns(category_expression()).order_by(AuditLog.time.desc(),AuditLog.id.desc()).limit(10000)).all():
            writer.writerow([csv_cell(v) for v in (row.id, as_utc(row.time).astimezone(VN_TZ).isoformat(), row.source, row.level, CATEGORIES[category], row.msg)])
        return Response("\ufeff" + output.getvalue(), mimetype="text/csv", headers={"Content-Disposition": "attachment; filename=nhat_ky_quet_bot.csv"})


if __name__ == "__main__":
    seed()
    app.run(host="0.0.0.0", port=8888)
