import os
import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from sqlalchemy import func, or_, select
from .models import AuditLog, Job, Source, Trend
from .industries import INDUSTRIES, classify
from .local_time import as_utc
from .job_freshness import recent_jobs_clause
from urllib.parse import urlparse



def industry_id(job):
    if job.sub_industry == "ai_training":
        return "ai_training"
    return classify(job.title, job.sub_industry, fallback=job.industry)


COMPANY_LOGOS = [
    ("gitlab", "/static/logos/gitlab.svg"),
    ("huawei", "/static/logos/huawei.svg"),
    ("olam", "/static/logos/olam.svg"),
    ("telus", "/static/logos/telus.svg"),
    ("lemon", "/static/logos/lemon.svg"),
    ("abnormal", "/static/logos/abnormal.svg"),
    ("carrot", "/static/logos/carrot.svg"),
    ("persol", "/static/logos/persol.svg"),
    ("cergy", "/static/logos/cergy.svg"),
    ("smc", "/static/logos/smc.svg"),
    ("ô xy", "/static/logos/oxy.svg"),
    ("oxy", "/static/logos/oxy.svg"),
    ("sct", "/static/logos/sct.svg"),
    ("amg", "/static/logos/amg.svg"),
    ("gk logistics", "/static/logos/gk.svg"),
    ("thiết bị điện", "/static/logos/thibidi.svg"),
    ("thibidi", "/static/logos/thibidi.svg"),
    ("yb", "/static/logos/yb.svg"),
    ("reddit", "/static/logos/reddit.svg"),
    ("shopee", "/static/logos/shopee.svg"),
    ("viettel", "/static/logos/viettel.svg"),
    ("fpt", "/static/logos/fpt.svg"),
    ("vnpt", "/static/logos/vnpt.svg"),
    ("mobifone", "/static/logos/mobifone.svg"),
    ("techcombank", "/static/logos/bank.svg"),
    ("mbbank", "/static/logos/mbbank.svg"),
    ("vietcombank", "/static/logos/vietcombank.svg"),
    ("vinfast", "/static/logos/vinfast.svg"),
    ("vinai", "/static/logos/vinai.svg"),
    ("ghtk", "/static/logos/ghtk.svg"),
    ("the coffee house", "/static/logos/thecoffeehouse.svg"),
    ("kms", "/static/logos/kms.svg"),
    ("turing", "/static/logos/turing.svg"),
    ("ncs", "/static/logos/ncs.svg"),
    ("careerviet", "/static/logos/careerviet.svg"),
    ("itviec", "/static/logos/itviec.svg"),
    ("remote ok", "/static/logos/remoteok.svg"),
    ("remotive", "/static/logos/remotive.svg"),
    ("dataannotation", "/static/logos/dataannotation.svg"),
    ("outlier", "/static/logos/outlier.svg")
]

def resolve_logo(company_name, source_name=""):
    c = (company_name or "").lower()
    for key, path in COMPANY_LOGOS:
        if key in c:
            return path
    s = (source_name or "").lower()
    if "careerviet" in s:
        return "/static/logos/careerviet.svg"
    if "itviec" in s:
        return "/static/logos/itviec.svg"
    if "remote ok" in s or "remoteok" in s:
        return "/static/logos/remoteok.svg"
    if "remotive" in s:
        return "/static/logos/remotive.svg"
    return "/static/logos/default_company.svg"

def job_dict(job):
    from .job_dates import posted_ago
    posted = posted_ago(job.published_at)
    data = {c.name: (getattr(job, c.name).isoformat() if isinstance(getattr(job, c.name), datetime) else getattr(job, c.name)) for c in Job.__table__.columns} | {"posted_ago": posted}
    data['industry'] = industry_id(job)
    if not data.get("logo_url") or data["logo_url"] == "/static/logos/default.svg":
        data["logo_url"] = resolve_logo(job.company, job.source)
    return data


def query_jobs(db, args, admin=False):
    query = select(Job).where(Job.is_active.is_(True), recent_jobs_clause())
    if not admin:
        query = query.where(Job.is_flagged.is_(False))
    elif args.get('flagged_only') == '1':
        query = query.where(Job.is_flagged.is_(True))
    for field in ("province", "sub_industry", "level", "market"):
        value = args.get(field, "all")
        if value and value != "all":
            query = query.where(getattr(Job, field) == value)
    source = args.get("source", "all")
    if source and source != "all":
        query = query.where(Job.source.ilike(f"%{source}%"))
    q = args.get("q", "").strip()[:100]
    if q:
        term = f"%{q}%"
        query = query.where(or_(Job.title.ilike(term), Job.company.ilike(term), Job.description.ilike(term), Job.province.ilike(term), Job.skills.cast(__import__("sqlalchemy").String).ilike(term)))
    tag = args.get("tag", "all")
    requested_industry = args.get('industry', 'all')
    if requested_industry not in ('all', '') or tag == 'security':
        # Use the same classifier as cards, snapshots and market totals, including legacy rows.
        candidates = db.execute(query.with_only_columns(Job.id, Job.title, Job.sub_industry, Job.industry)).all()
        matching = [row.id for row in candidates
                    if (requested_industry in ('all', '') or industry_id(row) == requested_industry)
                    and (tag != 'security' or industry_id(row) == 'cybersecurity')]
        query = query.where(Job.id.in_(matching))
    if tag == "ai_trainer":
        query = query.where(or_(Job.sub_industry == "ai_training", Job.title.ilike("%AI Trainer%"), Job.title.ilike("%gán nhãn%"), Job.title.ilike("%annotation%"), Job.title.ilike("%RLHF%")))
    elif tag == "remote":
        query = query.where(or_(Job.job_type == "remote", Job.province.ilike("%Remote%")))
    elif tag == "intern":
        query = query.where(or_(Job.level.in_(["intern", "fresher"]), Job.title.ilike("%thực tập%")))
    elif tag == "security":
        pass  # Shared classification applied above; never use substring %SOC%.
    elif tag not in ("all", ""):
        query = query.where(Job.title.ilike(f"%{tag[:30]}%"))
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    page = max(1, min(10000, int(args.get("page", 1))))
    limit = max(1, min(100, int(args.get("limit", 50))))
    jobs = db.scalars(query.order_by(Job.created_at.desc(), Job.id.desc()).offset((page - 1) * limit).limit(limit)).all()
    rows = [job_dict(j) for j in jobs]
    if admin and args.get('flagged_only') == '1':
        from .job_risk import assess_job
        for data, job in zip(rows, jobs):
            data['screening'] = assess_job(job)
            data['screening']['pending_note'] = 'Tin đang chờ duyệt. Đánh giá lại nội dung hiện có không tự thay quyết định kiểm duyệt.'
    return {"total": total, "jobs": rows}


def sample_signature(jobs):
    import hashlib, json
    from .source_health import source_key
    return hashlib.sha256(json.dumps({'version':'multisector-v4-unified-industry-source-date-0-29-vietnam',
        'sources':sorted({(urlparse(j.source_url).hostname or '').removeprefix('www.') for j in jobs}),
        'quota':os.getenv('CRAWL_JOBS_PER_SOURCE','60'), 'pages':os.getenv('CRAWL_LIST_PAGES','3'),
        'employer_quota':os.getenv('CRAWL_MAX_PER_EMPLOYER','6')},sort_keys=True).encode()).hexdigest()


def salary_midpoint(job):
    if not job.salary_min or not job.salary_max or not ('triệu' in job.salary_display.casefold() and 'tháng' in job.salary_display.casefold()):
        return None
    return (job.salary_min + job.salary_max) * 500_000


def trends(db, market='vietnam', days=30):
    from statistics import median
    from urllib.parse import urlparse
    from .local_time import VN_TZ
    if days not in (1, 7, 30):
        raise ValueError('Chỉ hỗ trợ so sánh 1, 7 hoặc 30 ngày')
    jobs = db.scalars(select(Job).where(Job.is_active.is_(True), Job.is_flagged.is_(False), Job.is_demo.is_(False), recent_jobs_clause())).all()
    all_jobs = jobs
    jobs = [j for j in jobs if j.market == market] if market != 'all' else jobs
    counts = Counter(industry_id(j) for j in jobs)
    signature = sample_signature(jobs)
    today = datetime.now(VN_TZ).date()
    histories = db.scalars(select(Trend).order_by(Trend.snapshot_date.desc())).all() if market == 'vietnam' else []
    history_dates = {r.snapshot_date for r in histories}
    comparable_dates = {r.snapshot_date for r in histories if r.sample_signature == signature}
    comparable = len(comparable_dates) >= days and market == 'vietnam'
    latest = {}
    for row in histories:
        if row.sample_signature == signature and row.snapshot_date == today - timedelta(days=days):
            latest.setdefault(row.industry_id, row)
    industries = []
    for key, name in INDUSTRIES.items():
        row = latest.get(key)
        growth = round((counts[key] - row.active_jobs_count) / row.active_jobs_count * 100,1) if comparable and row and row.active_jobs_count else None
        salaries = [value for j in jobs if industry_id(j) == key if (value := salary_midpoint(j)) is not None]
        salary_value = int(median(salaries)) if salaries else None
        industries.append({"id": key, "name": name, "growth": growth, "count": counts[key],
                           "avg_salary": f"{salary_value:,} VNĐ/tháng (n={len(salaries)})" if salary_value else "Chưa có dữ liệu",
                           "salary_sample_size": len(salaries), "median_salary_vnd": salary_value,
                           "trend": "up" if growth is not None and growth > 0 else "down" if growth is not None and growth < 0 else "neutral",
                           'baseline_count':row.active_jobs_count if row and comparable else None,
                           'change_count':counts[key]-row.active_jobs_count if row and comparable else None,
                           "badge": "Chưa đủ dữ liệu" if growth is None else "Biến động số tin trong mẫu"})
    source_types = {s.name: s.type for s in db.scalars(select(Source)).all()}
    sources = Counter(source_types.get(j.source, "job_board" if j.source in ("TopCV", "CareerViet") else "linkedin" if j.source == "LinkedIn" else "facebook_group" if "Facebook" in j.source else "career_site") for j in jobs)
    total = len(jobs)
    known_growth = [item for item in industries if item["growth"] is not None]
    rising = [item for item in known_growth if item['growth'] > 0]
    leader = max(rising, key=lambda item: item["growth"]) if rising else None
    decline = min(known_growth, key=lambda item: item["growth"]) if known_growth else None
    domains = Counter((urlparse(j.source_url).hostname or '').removeprefix('www.') for j in jobs)
    configured = db.scalars(select(Source)).all()
    active = [s for s in configured if s.status == 'active']
    from .source_health import unique_sources, source_key
    logical_active = unique_sources(active)
    provinces = Counter(j.province for j in jobs)
    coverage = {'market': market, 'sample_jobs': total, 'all_markets_jobs':len(all_jobs),
                'international_jobs':sum(j.market=='international' for j in all_jobs), 'unknown_market_jobs':sum(j.market=='unknown' for j in all_jobs),
                'employers':len({j.company.casefold().strip() for j in jobs}), 'source_domains':len(domains),
                'industry_groups_with_data':len([k for k in counts if k != 'other' and counts[k]]), 'industry_groups_configured':len(INDUSTRIES)-1,
                'unknown_industry_jobs':counts['other'],
                'missing_industries':[name for key,name in INDUSTRIES.items() if key!='other' and not counts[key]],
                'history_days':len(history_dates), 'comparable_days':len(comparable_dates),
                'has_30_day_baseline':any(row.sample_signature == signature and row.snapshot_date == today - timedelta(days=30) for row in histories),
                'history_supported':market=='vietnam',
                'published_date_known_percent':round(100*sum(bool(j.published_at) for j in jobs)/total,1) if total else 0,
                'verified_last_24h_percent':round(100*sum(bool(j.last_verified_at) and as_utc(j.last_verified_at) >= datetime.now(timezone.utc)-timedelta(days=1) for j in jobs)/total,1) if total else 0,
                'dominant_source_percent':round(100*max(domains.values())/total,1) if total else 0,
                'sources_enabled':len(logical_active), 'sources_requiring_access':sum(s.last_result=='access_required' for s in logical_active),
                'sources_with_success':len({source_key(s.url) for s in active if s.last_success_at}),
                'source_breakdown':[{'domain':key,'jobs':count} for key,count in domains.most_common()],
                'province_breakdown':[{'province':key,'jobs':count} for key,count in provinces.most_common()],
                'representative_of_whole_market':False,
                'publication_window':'Chỉ tin có ngày đăng gốc 0–29 ngày theo lịch Việt Nam (UTC+7); loại ngày thiếu hoặc ở tương lai.',
                'deduplication':'Các adapter Việt Nam bổ sung chống trùng theo tiêu đề, doanh nghiệp và tỉnh/thành chính. Tin cũ có thể còn dùng khóa tiêu đề và doanh nghiệp; thống kê địa phương chỉ tính địa điểm chính của tin nhiều nơi làm việc.',
                'sampling_limits':f"Giới hạn {os.getenv('CRAWL_JOBS_PER_SOURCE','60')} tin/nguồn/chu kỳ, {os.getenv('CRAWL_LIST_PAGES','3')} trang danh sách. Mẫu luân phiên giữa trang/danh mục để mở rộng nghề, không phản ánh tỷ trọng toàn nguồn. Nguồn lỗi không được xem là không có nhu cầu tuyển dụng.",
                'notice':'Đây là mẫu tin tuyển dụng trực tuyến thu thập được, chưa đại diện toàn thị trường lao động. Tăng số tin chưa tự khắc phục lệch nguồn, ngành và địa phương.'}
    security = next(i for i in industries if i['id']=='cybersecurity')['growth']
    current_leader = max(industries, key=lambda item:item['count']) if total else None
    security_count = counts['cybersecurity']
    tech_sources = Counter(j.source for j in jobs if industry_id(j) in ('it','cybersecurity'))
    skill_counts = Counter()
    for job in jobs:
        skill_counts.update({str(skill).strip().casefold() for skill in (job.skills or []) if str(skill).strip()})
    observations = []
    for date in sorted(history_dates, reverse=True)[:8]:
        rows = [row for row in histories if row.snapshot_date == date]
        complete = {row.industry_id for row in rows} == set(INDUSTRIES)
        observations.append({'date':date.isoformat(),
                             'jobs':sum(row.active_jobs_count for row in rows) if complete else None,
                             'comparable':complete and all(row.sample_signature == signature for row in rows)})
    return {"success": True, "period": f"{days}_days", 'comparison_days':days,
            'baseline_date':(today-timedelta(days=days)).isoformat(),
            'analysis':{'observations':observations,
                        'top_skills':[{'skill':key,'jobs':count} for key,count in skill_counts.most_common(8)],
                        'top_locations':[{'province':key,'jobs':count} for key,count in provinces.most_common(5)],
                        'it_count':counts['it'], 'security_count':counts['cybersecurity'],
                        'tech_sources':[{'source':key,'jobs':count} for key,count in tech_sources.most_common(8)],
                        'skills_jobs':sum(bool(j.skills) for j in jobs),
                        'collection_warning':'Biến động số tin còn chịu ảnh hưởng của nguồn truy cập, quota crawl và tin hết hạn.'},
            "updated_at": datetime.now(VN_TZ).isoformat(), 'coverage':coverage,
            "stats": {"total_openings": total, 'comparison_ready':bool(known_growth),
                      'current_leader':f"{current_leader['name']} ({current_leader['count']} tin)" if current_leader else 'Chưa có tin',
                      'security_count':security_count, 'security_share':round(100*security_count/total,1) if total else 0,
                      'employers':coverage['employers'],
                      "growth_leader": f"{leader['name']} ({leader['growth']:+.1f}%)" if leader else 'Chưa ghi nhận ngành tăng' if known_growth else "Chưa đủ dữ liệu",
                      "security_growth": f"{security:+.1f}%" if security is not None else "Chưa đủ dữ liệu",
                      "remote_ratio": f"{sum(j.job_type == 'remote' for j in jobs) / total * 100:.1f}%" if total else "Chưa đủ dữ liệu",
                      "decline_leader": f"{decline['name']} ({decline['growth']:+.1f}%)" if decline and decline["growth"] < 0 else 'Chưa ghi nhận ngành giảm' if known_growth else "Chưa đủ dữ liệu"},
            "sources_share": [{"source": key, "percent": round(sources[key] / total * 100, 1) if total else 0} for key in ("job_board", "linkedin", "facebook_group", "career_site")],
            "industries": industries}


def add_log(db, source, level, message):
    db.add(AuditLog(source=source[:100], level=level, msg=message[:2000]))


def snapshot(db):
    from .local_time import VN_TZ
    today = datetime.now(VN_TZ).date()
    jobs = db.scalars(select(Job).where(Job.is_active.is_(True), Job.is_flagged.is_(False), Job.is_demo.is_(False), Job.market == 'vietnam', recent_jobs_clause())).all()
    signature = sample_signature(jobs)
    for key in INDUSTRIES:
        subset = [j for j in jobs if industry_id(j) == key]
        salary = [value for j in subset if (value := salary_midpoint(j)) is not None]
        row = db.scalar(select(Trend).where(Trend.industry_id == key, Trend.snapshot_date == today))
        if row is None:
            row = Trend(industry_id=key, snapshot_date=today)
            db.add(row)
        row.active_jobs_count = len(subset)
        row.sample_signature = signature
        row.growth_rate_pct = None
        row.avg_salary_vnd = int(sum(salary) / len(salary)) if salary else None
