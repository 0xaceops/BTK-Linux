"""Local, data-grounded CareerHub assistant. No external model or API calls."""
import re
from collections import Counter
from statistics import median
from urllib.parse import urlparse

from sqlalchemy import select

from .career_intents import REFUSAL, contains, fold as _fold, interpret
from .career_guides import GUIDES
from .industries import INDUSTRIES
from .job_freshness import recent_jobs_clause
from .models import Job
from .services import industry_id, job_dict, salary_midpoint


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


def _current_jobs(db):
    return db.scalars(select(Job).where(
        Job.is_active.is_(True), Job.is_flagged.is_(False), Job.is_demo.is_(False),
        recent_jobs_clause(),
    ).order_by(Job.published_at.desc(), Job.id.desc())).all()


def _select_jobs(rows, query):
    selected = []
    for job in rows:
        if query['industries'] and industry_id(job) not in query['industries']:
            continue
        if query['location'] and _fold(query['location']).removeprefix('tp. ') not in _fold(job.province).removeprefix('tp. '):
            continue
        if query['market'] and job.market != query['market']:
            continue
        if query['remote'] and not (job.job_type == 'remote' or 'remote' in _fold(job.province)):
            continue
        description = ' '.join([job.description or '', *map(str,job.requirements or [])])
        profile = ' '.join([job.title, *map(str,job.skills or []), description])
        # Requested skills are hard requirements, never a weak bonus from common words.
        if any(not contains(profile, skill) for skill in query['skills']):
            continue
        if query['entry'] == 'intern' and not (job.level == 'intern' or re.search(r'thuc tap|\bintern(?:ship)?\b',_fold(job.title))):
            continue
        if query['entry'] == 'no_experience' and not (
            job.level in ('intern','fresher') or re.search(r'khong (?:yeu cau|can) kinh nghiem|no experience required',_fold(description))):
            continue
        selected.append(job)
    return selected


def _rank_jobs(rows, message, query):
    if query['industries'] or query['skills'] or query['location'] or query['remote'] or query['entry'] or query['market']:
        return rows
    # No recognized occupation: match the actual role/company phrase; never a single
    # weak word such as "phù hợp", "học" or "việc" in an unrelated job description.
    text = _fold(message)
    ranked=[]
    for job in rows:
        title_words=[word for word in re.findall(r'\w+',_fold(job.title)) if len(word)>2]
        hits=sum(contains(text,word) for word in title_words)
        if title_words and hits >= max(2,(len(title_words)+1)//2):
            ranked.append((hits,job))
    return [job for _,job in sorted(ranked,key=lambda pair:pair[0],reverse=True)]


def reply(db, message, context=None):
    """Interpret career-only requests and answer from current public job records."""
    message=str(message or '').strip()[:500]
    text=_fold(message)
    if not message:
        return {'answer':'Bạn muốn tìm hiểu ngành nào, tìm việc, xem kỹ năng hay mức lương?', 'context':{}}
    if re.fullmatch(r'(?:xin chao|chao(?: ban)?|hello|hi)[!. ]*',text):
        return {'answer':'Chào bạn! Tôi hỗ trợ tra cứu các ngành nghề, tìm việc, xem kỹ năng và mức lương trong dữ liệu CareerHub. Bạn đang học hoặc làm ngành nào?', 'context':{}}
    initial=interpret(message)
    if initial['blocked']:
        return {'answer':REFUSAL,'context':{}}
    rows=_current_jobs(db)
    query=interpret(message,context,locations=[job.province for job in rows if job.province])
    if not query['allowed']:
        return {'answer':REFUSAL,'context':{}}
    state={key:query[key] for key in ('industries','skills','location','market','remote','entry')}
    def response(answer, jobs=None):
        result={'answer':answer,'context':state}
        if jobs is not None:
            result['jobs']=[_job_card(job) for job in jobs[:3]]
        return result
    if contains(text,'cv') or 'so khop' in text or 'ho so' in text:
        return response('Mở “AI So khớp CV”, nhập nội dung CV hoặc tải PDF/DOCX để so khớp. Kết quả là độ tương đồng với tin trong kho, không phải bảo đảm được tuyển. Khi máy AI chưa sẵn sàng, hệ thống có thể dùng đối chiếu từ khóa nội bộ.')
    if 'chatbot' in text or 'tro ly' in text:
        return response('Tôi là trợ lý tra cứu CareerHub chạy nội bộ: tìm tin và tổng hợp kỹ năng/lương từ dữ liệu đã thu thập. Tôi hiện dùng bộ hiểu ý định và quy tắc, chưa phải mô hình hội thoại sinh văn bản. Hội thoại không được gửi đến API AI bên ngoài.')
    if any(term in text for term in ('nguon tin','du lieu','crawl','cap nhat')) and not query['industries']:
        return response('Tin tuyển dụng được thu thập từ các nguồn và trang doanh nghiệp. Chỉ tin công khai đang hoạt động, không bị gắn cờ và có ngày đăng gốc dưới 30 ngày được tra cứu. Nguồn lỗi hoặc cần quyền truy cập có thể làm thiếu mẫu.')
    if any(term in text for term in ('cach ung tuyen','nop don the nao','xem chi tiet')):
        return response('Mở một tin để xem mô tả, yêu cầu và quyền lợi. Chọn “Ứng tuyển/Xem bài đăng gốc” để nộp hồ sơ theo hướng dẫn của nguồn tuyển dụng.')
    selected=_select_jobs(rows,query)
    scope=', '.join(INDUSTRIES[key] for key in query['industries']) or 'các ngành'
    scope += f" tại {query['location']}" if query['location'] else ''
    scope += ' · '+('Việt Nam' if query['market']=='vietnam' else 'Quốc tế' if query['market']=='international' else 'cả Việt Nam và quốc tế')
    if query['industries'] and re.search(r'la gi|ra lam gi|lam nghe gi|gioi thieu|tim hieu ve',text):
        parts=[]
        for key in query['industries']:
            description,roles=GUIDES[key]
            parts.append(f'{INDUSTRIES[key]}: {description} Vai trò thường gặp: {roles}.')
        return response(' '.join(parts)+' Đây là thông tin định hướng chung. Bạn muốn xem tin đang tuyển, kỹ năng hay mức lương?')
    if query['intent']=='market':
        counts=Counter(industry_id(job) for job in selected)
        leaders=', '.join(f'{INDUSTRIES[key]}: {count} tin' for key,count in counts.most_common(3))
        return response(f'Mẫu hiện có về {scope}: {len(selected)} tin. '+(leaders+'. ' if leaders else '')+'Đây là cơ cấu tin đang có, chưa phải tăng/giảm theo thời gian. Mở “Xu hướng thị trường” để chọn mốc so sánh có lịch sử thật.')
    if query['intent']=='skills':
        counts=Counter()
        for job in selected:
            counts.update({str(skill).strip().casefold() for skill in (job.skills or []) if str(skill).strip()})
        if not counts:
            return response(f'Chưa có đủ kỹ năng được trích xuất từ tin về {scope} để kết luận nhà tuyển dụng yêu cầu gì. Bạn có thể xem yêu cầu trong bài gốc hoặc hỏi một vị trí cụ thể.',selected)
        items='; '.join(f'{skill} ({count} tin)' for skill,count in counts.most_common(8))
        return response(f'Trong {len(selected)} tin về {scope}, kỹ năng đã trích xuất gồm: {items}. Đây là số lần xuất hiện trong mẫu; mức ưu tiên phụ thuộc từng vị trí.',selected)
    if query['intent']=='salary':
        amounts=[value for job in selected if job.market=='vietnam' if (value:=salary_midpoint(job)) is not None]
        if not amounts:
            return response(f'Chưa có đủ dải lương tháng VND công khai từ tin Việt Nam về {scope}. Các thẻ bên dưới giữ nguyên mức lương của nguồn; không đổi USD/năm thành lương tháng hay suy mức “thỏa thuận”.',selected)
        return response(f'Với {scope}, trung vị điểm giữa dải lương tháng VND công bố là {median(amounts)/1000000:,.1f} triệu/tháng, từ {len(amounts)} tin Việt Nam. Đây là mức chào trong mẫu, không phải lương đảm bảo hoặc thu nhập bình quân.',selected)
    matches=_rank_jobs(selected,message,query)
    if matches:
        return response(f'Có {len(matches)} tin đáp ứng bộ lọc về {scope}; dưới đây là tối đa 3 tin mới nhất. Chưa đủ thông tin để đánh giá đầy đủ độ phù hợp hồ sơ; hãy xem yêu cầu ở bài gốc.'+(' Tin remote có thể giới hạn quốc gia nhận hồ sơ.' if query['remote'] else ''),matches)
    if query['industries'] or query['skills'] or query['location'] or query['remote'] or query['entry']:
        return response(f'Chưa tìm thấy tin đáp ứng bộ lọc về {scope} trong kho hiện tại. Điều này không có nghĩa ngành không tuyển. Bạn có thể đổi địa điểm, mức kinh nghiệm hoặc bỏ bớt kỹ năng yêu cầu.',[])
    return response('Bạn cho biết ngành hoặc vị trí muốn tìm, kỹ năng chính và địa điểm nhé. Tôi có thể tra cứu việc làm, kỹ năng, mức lương và cơ cấu ngành từ dữ liệu CareerHub.',[])
