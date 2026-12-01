"""Import text supplied by an authorized admin with a verified employer link."""
import hashlib
import html
from urllib.parse import urlparse
from .models import Job
from .verified_jobs import sections, persist_verified
from .text_normalization import normalize_text
from .job_dates import parse_source_date
from .crawlers import safe_public_url, risk_score, SKILLS, normalize_province


def import_supplied_post(db, source, data):
    title = normalize_text(data.get('title'))
    company = normalize_text(data.get('company'))
    content = normalize_text(data.get('text'))
    original = str(data.get('source_url') or '').strip()
    employer = str(data.get('apply_url') or '').strip()
    if not title or len(title)>255 or not company or len(company)>255 or not 100<=len(content)<=30000:
        raise ValueError('Cần tiêu đề, tên doanh nghiệp và nội dung gốc từ 100 đến 30.000 ký tự')
    if not safe_public_url(original) or not safe_public_url(employer):
        raise ValueError('Cần URL nguồn gốc và URL tuyển dụng doanh nghiệp dạng HTTPS công khai')
    if (urlparse(employer).hostname or '').removeprefix('www.') in ('facebook.com','linkedin.com'):
        raise ValueError('Cần link JD công khai của doanh nghiệp để xác minh; link mạng xã hội được giữ ở mục nguồn gốc')
    body = ''.join('<p>'+html.escape(line)+'</p>' for line in content.splitlines() if line.strip())
    parts = sections(body)
    score = risk_score(content)
    published = parse_source_date(data.get('published_at'))
    if data.get('published_at') and not published:
        raise ValueError('Ngày nguồn không hợp lệ')
    job = Job(title=title,company=company,source=source.name,source_url=original,apply_url=employer,
              province=normalize_province(data['province']) if data.get('province') else 'Chưa xác định',
              address=normalize_text(data.get('address')),industry='other',sub_industry='',
              salary_display=normalize_text(data.get('salary_display'))[:100] or 'Thỏa thuận',
              level='unspecified',job_type='fulltime',description=content,**parts,
              skills=[s for s in SKILLS if s.casefold() in content.casefold()],
              published_at=published,content_hash=hashlib.md5(f'{title.casefold()}|{company.casefold()}'.encode()).hexdigest(),
              risk_score=score,is_flagged=score>70,is_demo=False)
    persist_verified(db,job)
    return job.content_hash
