"""Local, data-grounded CareerHub assistant. No external model or API calls."""
import re
import unicodedata
from collections import Counter
from urllib.parse import urlparse

from sqlalchemy import select

from .industries import INDUSTRIES, classify
from .job_freshness import recent_jobs_clause
from .models import Job
from .services import industry_id, job_dict


STOPWORDS = {
    'toi', 'minh', 'ban', 'giup', 'voi', 'cho', 'mot', 'cac', 'co', 'nao', 'la',
    'the', 'nhe', 'xin', 'hoi', 'tim', 'kiem', 'viec', 'lam', 'cong', 'ty',
    'tuyen', 'dung', 'vi', 'tri', 'o', 'tai', 'duoc', 'khong', 'the', 'hay',
    'muon', 'can', 'cho', 'xem', 've', 'nhu', 'the', 'tren', 'cua', 'bao',
    'hoc', 'thi', 'phu', 'hop', 'dang', 'nganh', 'chuyen', 'tot', 'nghiep',
}
DOMAIN_TERMS = {
    'careerhub', 'career', 'job', 'jobs', 'cv', 'remote', 'misa', 'linkedin', 'ai', 'hr', 'it', 'qc',
    'topcv', 'careerviet', 'jobsgo', 'facebook', 'crawler', 'crawl', 'ai',
    'it', 'hr', 'qc', 'soc', 'python', 'excel', 'sql', 'docker', 'tuyen',
    'dung', 'luong', 'nganh', 'thi', 'truong', 'nguon', 'du', 'lieu',
    'phong', 'ke', 'toan', 'ban', 'hang', 'marketing', 'logistics', 'kho',
    'van', 'bao', 'hiem', 'ngan', 'hang', 'security', 'an', 'toan', 'thong',
    'tin', 'ha', 'noi', 'can', 'tho', 'da', 'nang', 'hcm', 'ho', 'chi', 'minh',
    'hai', 'phong', 'mau', 'dai', 'dien', 'tim', 'ung', 'vien', 'cong', 'viec',
    'attt', 'cntt', 'pentest', 'infosec', 'cybersecurity',
}
SHORT_TERMS = {'ai', 'it', 'hr', 'qc', 'cv'}


def _fold(value):
    value = str(value or '').casefold().replace('đ', 'd')
    return ''.join(char for char in unicodedata.normalize('NFD', value)
                   if unicodedata.category(char) != 'Mn')


def _tokens(value):
    return {word for word in re.findall(r'[a-z0-9]+', _fold(value))
            if (len(word) >= 3 or word in SHORT_TERMS) and word not in STOPWORDS}


def _is_career_related(message):
    folded = _fold(message)
    return any(term in folded for term in (
        'viec lam', 'tuyen dung', 'cong viec', 'careerhub', 'career hub', 'job', 'chatbot',
        'tro ly', 'huong dan', 'cv', 'luong', 'nganh nghe', 'thi truong', 'remote', 'so khop', 'ung tuyen',
        'nguon tin', 'du lieu', 'crawl', 'misa', 'ke toan', 'marketing', 'logistics',
        'an toan thong tin', 'ha noi', 'ho chi minh', 'da nang', 'can tho', 'hai phong',
        'co hoi', 'nha tuyen dung', 'phuc loi', 'kinh nghiem', 'ky nang',
    )) or bool(_tokens(message) & DOMAIN_TERMS)


def _safe_job_url(job):
    for value in (job.apply_url, job.source_url):
        try:
            parsed = urlparse(value or '')
            if parsed.scheme == 'https' and parsed.hostname and not parsed.username and not parsed.password:
                return value
        except ValueError:
            continue
    return ''


def _job_card(job):
    item = job_dict(job)
    return {
        'id': job.id,
        'title': item.get('title') or 'Vị trí chưa có tên',
        'company': item.get('company') or 'Chưa rõ doanh nghiệp',
        'province': item.get('province') or 'Chưa rõ địa điểm',
        'salary': item.get('salary_display') or 'Thỏa thuận',
        'posted_ago': item.get('posted_ago') or '',
        'url': _safe_job_url(job),
    }


def _search_jobs(db, message):
    terms = _tokens(message)
    text = _fold(message)
    security_intent = bool(re.search(r'\b(?:security|cybersecurity|infosec|pentest|soc|attt)\b|an toan thong tin|an ninh mang|bao mat', text))
    intended = 'cybersecurity' if security_intent else classify(message)
    remote = bool(re.search(r'\bremote\b|tu xa', text))
    location = next((value for pattern,value in (
        (r'ha noi|hanoi', 'ha noi'), (r'da nang|danang', 'da nang'),
        (r'ho chi minh|\bhcm\b|sai gon', 'ho chi minh'),
        (r'can tho', 'can tho'), (r'hai phong', 'hai phong')) if re.search(pattern,text)), None)
    terms -= {'noi','nang','minh','chi','sai','gon','tho','hai','phong','hanoi','danang','hcm','remote','quoc','viet','nam'}
    if location:
        terms -= set(location.split())
    if not terms and intended == 'other' and not remote and not location:
        return []
    rows = db.scalars(select(Job).where(
        Job.is_active.is_(True), Job.is_flagged.is_(False), Job.is_demo.is_(False),
        recent_jobs_clause(),
    ).order_by(Job.published_at.desc(), Job.id.desc())).all()
    ranked = []
    for job in rows:
        if intended != 'other' and industry_id(job) != intended:
            continue
        if remote and not (job.job_type == 'remote' or 'remote' in _fold(job.province)):
            continue
        if location and location not in _fold(job.province):
            continue
        if ('viet nam' in text or 'vietnam' in text) and job.market != 'vietnam':
            continue
        if 'quoc te' in text and job.market != 'international':
            continue
        title = _fold(job.title)
        company = _fold(job.company)
        province = _fold(job.province)
        skills = _fold(' '.join(str(value) for value in (job.skills or [])))
        score = 0
        hits = 0
        for term in terms:
            pattern = r'(?<!\w)' + re.escape(term) + r'(?!\w)'
            if re.search(pattern, title):
                score += 5
                hits += 1
            elif re.search(pattern, skills):
                score += 4
                hits += 1
            elif re.search(pattern, company) or re.search(pattern, province):
                score += 3
                hits += 1
        minimum_hits = 1 if len(terms) <= 2 else max(2, (len(terms) + 1) // 2)
        if intended != 'other' or (not terms and (remote or location)) or (score and hits >= minimum_hits):
            ranked.append((score, hits, job))
    ranked.sort(key=lambda row: (row[0], row[1], row[2].published_at), reverse=True)
    return [_job_card(job) for _, _, job in ranked[:3]]


def _market_summary(db, market='vietnam'):
    rows = db.scalars(select(Job).where(
        Job.is_active.is_(True), Job.is_flagged.is_(False), Job.is_demo.is_(False),
        recent_jobs_clause(),
    )).all()
    rows = [job for job in rows if market == 'all' or job.market == market]
    counts = Counter(industry_id(job) for job in rows)
    top = [(INDUSTRIES.get(key, key), count) for key, count in counts.most_common(3) if key != 'other']
    return len(rows), top


def reply(db, message):
    """Return a short response and up to three matching current job records."""
    message = str(message or '').strip()[:500]
    if not message:
        return {'answer': 'Bạn có thể hỏi về việc làm, ngành nghề, địa điểm, mức lương, xu hướng thị trường hoặc cách so khớp CV.'}

    text = _fold(message)
    if any(word in text for word in ('xin chao', 'chao ban', 'hello', 'hi ')) and len(text.split()) <= 5:
        return {'answer': 'Chào bạn! Mình có thể giúp tìm việc trong dữ liệu CareerHub, xem thông tin thị trường hoặc hướng dẫn dùng chức năng so khớp CV.'}
    if not _is_career_related(message):
        return {'answer': 'Mình chỉ hỗ trợ các nội dung về việc làm, tuyển dụng, thị trường lao động và chức năng CareerHub. Bạn thử hỏi “Tìm việc kế toán ở Hà Nội” hoặc “Cách so khớp CV”.'}

    if 'cv' in _tokens(message) or 'so khop' in text or 'ho so' in text:
        return {'answer': 'Để so khớp CV, mở mục “AI So khớp CV”, nhập nội dung CV hoặc tải PDF/DOCX. Hệ thống xử lý trên máy chủ nội bộ, đối chiếu với tin đang hiển thị và gợi ý kỹ năng còn thiếu. Không gửi thông tin nhạy cảm không cần thiết.'}
    if any(term in text for term in ('chatbot', 'tro ly', 'noi bo')):
        return {'answer': 'Trợ lý này chạy trong cụm máy chủ CareerHub, tra cứu PostgreSQL và dùng quy tắc nội bộ; hội thoại không được gửi tới API AI bên ngoài hoặc lưu lại sau khi tải lại trang. Chức năng so khớp CV dùng dịch vụ AI nội bộ riêng.'}
    if any(term in text for term in ('xu huong', 'thi truong', 'nganh nao', 'nhu cau tuyen dung')):
        total, top = _market_summary(db)
        if not total:
            return {'answer': 'Hiện chưa có tin Việt Nam đủ điều kiện trong dữ liệu 30 ngày để tóm tắt xu hướng.'}
        leaders = ', '.join(f'{name} ({count} tin)' for name, count in top) or 'chưa đủ dữ liệu phân nhóm ngành'
        return {'answer': f'CareerHub hiện có {total} tin Việt Nam còn hoạt động, đăng trong 30 ngày gần đây. Nhóm có nhiều tin nhất trong mẫu: {leaders}. Đây là dữ liệu thu thập từ các nguồn trực tuyến, chưa đại diện toàn thị trường.'}
    if any(term in text for term in ('nguon tin', 'du lieu', 'crawl', 'crawler', 'cap nhat')):
        return {'answer': 'CareerHub tổng hợp tin từ các trang tuyển dụng và trang tuyển dụng doanh nghiệp. Tin hiển thị được lọc theo ngày đăng gốc dưới 30 ngày; một số nguồn cần quyền truy cập hoặc có thể giới hạn crawler. Số liệu là mẫu đã thu thập, không đại diện toàn bộ thị trường.'}
    if any(term in text for term in ('ung tuyen', 'nop don', 'apply', 'chi tiet')):
        return {'answer': 'Mở thẻ việc làm để xem mô tả và yêu cầu. Nút “Ứng tuyển” hoặc “Xem bài đăng gốc” đưa bạn tới trang tuyển dụng của nguồn đăng tin.'}
    if 'remote' in text or 'tu xa' in text:
        jobs = _search_jobs(db, message)
        return {'answer': 'Mình tìm các tin remote trong dữ liệu CareerHub. Phạm vi nhận hồ sơ phụ thuộc từng tin; “Remote” không đồng nghĩa doanh nghiệp tuyển ứng viên ở mọi quốc gia.', 'jobs': jobs}

    jobs = _search_jobs(db, message)
    if jobs:
        return {'answer': f'Đây là {len(jobs)} gợi ý theo lĩnh vực hoặc từ khóa bạn hỏi, trong dữ liệu hiện có (gồm cả tin quốc tế). Chưa đủ thông tin về kinh nghiệm và kỹ năng của bạn để đánh giá mức phù hợp; hãy xem yêu cầu ở bài gốc.', 'jobs': jobs}
    return {'answer': 'Mình chưa tìm thấy tin phù hợp trong dữ liệu hiện có. Bạn thử đổi từ khóa vị trí, kỹ năng hoặc địa điểm; tin hiển thị chỉ gồm bài đăng gốc dưới 30 ngày.'}
