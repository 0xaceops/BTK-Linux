"""CareerHub retrieval with optional local dialogue understanding and bounded fallback."""
import re
from collections import Counter
from functools import lru_cache
from statistics import median
from urllib.parse import urlparse

from sqlalchemy import select

from .career_intents import REFUSAL, contains, fold as _fold, interpret
from .career_guides import GUIDES
from .industries import INDUSTRIES
from .job_freshness import recent_jobs_clause
from .models import Job
from .services import industry_id, job_dict, salary_midpoint


@lru_cache(maxsize=256)
def _skill_labels(profile):
    from .cv_knowledge import mentions
    return frozenset(mentions(profile))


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
        known = _skill_labels(profile) if query['skills'] else ()
        if any(not contains(profile, skill) and skill not in known for skill in query['skills']):
            continue
        if query.get('roles') and not any(contains(job.title, role) for role in query['roles']):
            continue
        if query['entry'] == 'intern' and not (job.level == 'intern' or re.search(r'thuc tap|\bintern(?:ship)?\b',_fold(job.title))):
            continue
        if query['entry'] == 'no_experience' and not (
            job.level in ('intern','fresher') or re.search(r'khong (?:yeu cau|can) kinh nghiem|no experience required',_fold(description))):
            continue
        selected.append(job)
    return selected


def _rank_jobs(rows, message, query):
    if query['industries'] or query['skills'] or query.get('roles') or query['location'] or query['remote'] or query['entry'] or query['market']:
        if query.get('profile_skills'):
            def score(job):
                profile=' '.join([job.title, job.description or '', *map(str,job.skills or [])])
                known=_skill_labels(profile)
                return sum(skill in known or contains(profile,skill) for skill in query['profile_skills'])
            return sorted(rows,key=score,reverse=True)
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
    # Scope is checked before the LLM or vacancy retrieval. A mistaken model plan
    # or old career filters must never turn an unrelated question into job search.
    if not interpret(message,context)['allowed']:
        return {'answer':REFUSAL,'context':{},'jobs':[]}
    from .career_llm import remote_plan
    plan=remote_plan(message,context)
    rows=None if plan else _current_jobs(db)
    query=plan if plan else interpret(message,context,locations=[job.province for job in rows if job.province])
    if plan:
        # The model understands intent, but may not invent restrictive search filters.
        # Only explicit requests or the bounded follow-up policy authorize filters.
        plan=dict(plan)
        grounded=interpret(message,context)
        for key in ('location','market','remote','entry','skills','profile_skills'):
            plan[key]=grounded[key]
        plan['roles']=[role for role in plan.get('roles',[])
                       if contains(message,role) or role in grounded['roles']]
        # Explicit recognized sectors cannot be widened by a model prediction.
        if initial['industries']:
            plan['industries']=[k for k in plan['industries'] if k in initial['industries']] or initial['industries']
        if initial['location']:
            plan['location']=initial['location']
        query=plan
    if not query['allowed']:
        return {'answer':REFUSAL,'context':{},'jobs':[]}
    state={key:query.get(key,[]) if key in ('roles','profile_skills') else query[key]
           for key in ('industries','skills','location','market','remote','entry','roles','profile_skills')}
    def response(answer, jobs=None):
        result={'answer':answer,'context':state,'engine':'local_llm' if plan else 'local_rules'}
        if plan:result['model']=plan['model']
        if jobs is not None:
            result['jobs']=[_job_card(job) for job in jobs[:3]]
        return result
    if query['intent']=='cv' or (query['intent']!='advice' and (contains(text,'cv') or 'so khop' in text or 'ho so' in text)):
        return response('Mở “AI So khớp CV”, nhập nội dung CV hoặc tải PDF/DOCX để so khớp. Kết quả là độ tương đồng với tin trong kho, không phải bảo đảm được tuyển. Khi máy AI chưa sẵn sàng, hệ thống có thể dùng đối chiếu từ khóa nội bộ.')
    if query['intent']=='advice' and query.get('guidance'):
        return response('Định hướng tham khảo: '+query['guidance'])
    if 'chatbot' in text or 'tro ly' in text:
        return response('Tôi giúp tìm việc, tra cứu kỹ năng/lương và định hướng nghề nghiệp. '+
                        ('Lượt này dùng model hội thoại chạy trên máy của nhóm để hiểu câu hỏi. ' if plan else
                         'Lượt này dùng chế độ tra cứu dự phòng. ')+
                        'Tin và số liệu được lấy từ kho CareerHub; tư vấn định hướng là thông tin tham khảo.')
    if query['intent']=='help':
        return response('Bạn có thể hỏi việc đang tuyển, kỹ năng, mức lương, cách chuẩn bị CV và định hướng nghề nghiệp. Hãy nêu ngành hoặc vị trí, địa điểm và kinh nghiệm để tôi hỗ trợ cụ thể hơn.')
    if any(term in text for term in ('nguon tin','du lieu','crawl','cap nhat')) and not query['industries']:
        return response('Tin tuyển dụng được thu thập từ các nguồn và trang doanh nghiệp. Chỉ tin công khai đang hoạt động, không bị gắn cờ và có ngày đăng gốc dưới 30 ngày được tra cứu. Nguồn lỗi hoặc cần quyền truy cập có thể làm thiếu mẫu.')
    if any(term in text for term in ('cach ung tuyen','nop don the nao','xem chi tiet')):
        return response('Mở một tin để xem mô tả, yêu cầu và quyền lợi. Chọn “Ứng tuyển/Xem bài đăng gốc” để nộp hồ sơ theo hướng dẫn của nguồn tuyển dụng.')
    if rows is None:
        rows=_current_jobs(db)
    selected=_select_jobs(rows,query)
    scope=', '.join(INDUSTRIES[key] for key in query['industries']) or 'các ngành'
    scope += f" tại {query['location']}" if query['location'] else ''
    scope += ' · '+('Việt Nam' if query['market']=='vietnam' else 'Quốc tế' if query['market']=='international' else 'cả Việt Nam và quốc tế')
    if query['entry']:
        scope += ' · '+('thực tập' if query['entry']=='intern' else 'không yêu cầu kinh nghiệm')
    if query['skills']:
        scope += ' · yêu cầu '+', '.join(query['skills'])
    if query['industries'] and (query['intent']=='advice' or re.search(r'la gi|ra lam gi|lam nghe gi|gioi thieu|tim hieu ve',text)):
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
        ordering='ưu tiên kỹ năng bạn đã nêu' if query.get('profile_skills') else 'mới nhất'
        return response(f'Có {len(matches)} tin đáp ứng bộ lọc về {scope}; dưới đây là tối đa 3 tin {ordering}. Chưa đủ thông tin để đánh giá đầy đủ độ phù hợp hồ sơ; hãy xem yêu cầu ở bài gốc.'+(' Tin remote có thể giới hạn quốc gia nhận hồ sơ.' if query['remote'] else ''),matches)
    if query['industries'] or query['skills'] or query.get('roles') or query['location'] or query['remote'] or query['entry']:
        alternatives=[]
        if query['location']:alternatives.append('mở rộng địa điểm')
        if query['entry']:alternatives.append('đổi mức kinh nghiệm')
        if query['skills']:alternatives.append('bỏ bớt kỹ năng bắt buộc')
        if query['roles']:alternatives.append('mở rộng vị trí')
        suggestion=(' Bạn có thể '+', '.join(alternatives)+'.') if alternatives else ' Bạn có thể thử lại khi có thêm tin mới.'
        return response(f'Chưa tìm thấy tin đáp ứng bộ lọc về {scope} trong kho hiện tại. Điều này không có nghĩa ngành không tuyển.'+suggestion,[])
    return response('Bạn cho biết ngành hoặc vị trí muốn tìm, kỹ năng chính và địa điểm nhé. Tôi có thể tra cứu việc làm, kỹ năng, mức lương và cơ cấu ngành từ dữ liệu CareerHub.',[])
