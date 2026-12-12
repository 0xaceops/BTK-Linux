"""Bounded career query interpretation, shared by all occupational groups."""
import re
import unicodedata

from .ai_engine import SKILL_TERMS
from .industries import INDUSTRIES, PATTERNS


REFUSAL = ('Tôi được tạo ra để hỗ trợ tìm việc, tra cứu ngành nghề, kỹ năng, mức lương '
           'trong tin tuyển dụng, chuẩn bị CV và hướng dẫn sử dụng CareerHub. '
           'Tôi không trả lời các câu hỏi ngoài phạm vi này. Bạn muốn tìm hiểu ngành nghề nào?')


def fold(value):
    return ''.join(c for c in unicodedata.normalize('NFD', str(value or '').casefold().replace('đ','d'))
                   if unicodedata.category(c) != 'Mn')


def contains(text, phrase):
    return bool(re.search(r'(?<!\w)' + re.escape(fold(phrase)) + r'(?!\w)', fold(text)))


ALIASES = {
    'cybersecurity':['security','infosec','ATTT','SOC','an toàn thông tin','bảo mật'],
    'it':['CNTT','IT','công nghệ thông tin','lập trình','khoa học máy tính','trí tuệ nhân tạo'],
    'ai_training':['gán nhãn','AI training','đào tạo AI'],
    'engineering':['cơ khí','điện tử','tự động hóa'],
    'manufacturing':['sản xuất','chất lượng','QA','QC'],
    'logistics':['logistics','xuất nhập khẩu','chuỗi cung ứng','kho vận'],
    'finance':['kế toán','kiểm toán','tài chính'],
    'banking_insurance':['ngân hàng','bảo hiểm'],
    'sales':['bán hàng','kinh doanh'],
    'marketing':['marketing','truyền thông','thương mại điện tử'],
    'admin_hr':['nhân sự','hành chính','HR'],
    'healthcare':['y tế','dược','điều dưỡng','ngành y'],
    'education':['giáo dục','giảng dạy','sư phạm'],
    'hospitality':['nhà hàng','khách sạn'],
    'tourism':['du lịch','lữ hành'],
    'retail':['bán lẻ','dịch vụ khách hàng'],
    'real_estate':['bất động sản'],
    'construction':['xây dựng','kiến trúc'],
    'legal':['pháp lý','luật','pháp chế'],
    'design':['thiết kế','sáng tạo','đồ họa'],
    'agriculture':['nông nghiệp','thực phẩm'],
    'energy':['năng lượng','môi trường'],
}

SKILLS = tuple(dict.fromkeys(SKILL_TERMS + [
    'JavaScript','TypeScript','C++','C#','AutoCAD','Photoshop','Illustrator',
    'SAP','Power BI','IELTS','SEO','Word','Figma','SolidWorks','Kotlin','PHP',
]))


def _profile_and_required_skills(text, skills):
    """Separate a person's stated skills from requirements for the requested job."""
    start = re.search(
        r'\b(?:em|toi|minh|to)\s+(?:(?:da|dang|chi|cung)\s+)*'
        r'(?:biet|hoc|su dung|thanh thao|co ky nang|co kinh nghiem(?: ve| voi)?)\b|'
        r'\bvoi ky nang\b', text)
    if not start:
        return skills, []
    rest = text[start.end():]
    boundary = re.search(r'\b(?:muon|tim|kiem|ung tuyen|nhung|bat buoc|yeu cau|phai co)\b', rest)
    end = start.end() + boundary.start() if boundary else len(text)
    profile_text = text[start.start():end]
    requested_text = text[:start.start()] + ' ' + text[end:]
    profile = [skill for skill in skills if contains(profile_text, skill)]
    required = [skill for skill in skills if skill not in profile or contains(requested_text, skill)]
    return required, profile


def _is_career_followup(text, locations):
    """Accept bounded filter questions, never an arbitrary sentence starting 'con'.

    Accent folding makes Vietnamese 'con' (animal classifier) and 'còn' identical.
    A recognized place or career parameter must occupy the follow-up sentence.
    """
    places={re.sub(r'^(?:tp\.?|tinh|thanh pho)\s*','',fold(place)) for place in locations if place}
    places.update(('hanoi','hcm','sai gon','danang'))
    place_pattern='|'.join(re.escape(place) for place in sorted(places,key=len,reverse=True) if place)
    prefix=r'(?:(?:(?:con|the|vay)\s+)?(?:chi\s+)?(?:o|tai)\s+|(?:con|the|vay)\s+)?'
    suffix=r'(?:\s+(?:thi sao|the nao|co khong|duoc khong|nua|nhe|a))?[?!. ]*'
    location=prefix+r'(?:(?:tp\.?|tinh|thanh pho)\s*)?(?:'+place_pattern+r')'+suffix
    topic=(r'(?:(?:con|the|vay)\s+)?(?:(?:can|can co|can hoc|can biet|yeu cau)\s+)?'
           r'(?:ky nang|muc luong|luong|thu nhap|kinh nghiem)'
           r'(?:\s+(?:gi|nao|bao nhieu|khoang bao nhieu|the nao|ra sao|co cao khong))?'+suffix)
    qualifier=(r'(?:(?:con|the|vay)\s+)?(?:remote|lam tu xa|thuc tap|intern(?:ship)?|'
               r'fresher|chua co kinh nghiem|khong yeu cau kinh nghiem|quoc te|nuoc ngoai)'+suffix)
    return any(re.fullmatch(pattern,text) for pattern in (location,topic,qualifier))


def _asks_personal_occupation(text):
    """A person's biography is outside vacancy search and occupational guidance.

    Recognize question structure rather than maintaining a list of celebrities.
    Generic roles, fields and questions about the user's own career remain valid.
    """
    match=re.search(r'(?:nghe nghiep|cong viec|nganh nghe)\s+cua\s+(.+?)'
                    r'(?:\s+(?:la gi|the nao|ra sao)|[?!.]|$)',text)
    if not match:
        match=re.fullmatch(r'(.+?)\s+(?:lam (?:nghe|cong viec|nganh) gi|thuoc nganh nao)[?!. ]*',text)
    if not match:
        return False
    subject=match.group(1)
    if re.search(r'\b(?:toi|em|minh|ban than|chung toi|chung em|ban)\b',subject):
        return False
    if re.search(r'\b(?:nganh|nghe|vi tri|nhan vien|chuyen vien|ky su|sinh vien|ung vien|'
                 r'giam doc|quan ly|nguoi hoc|nguoi moi)\b',subject):
        return False
    if any(contains(subject,alias) for aliases in ALIASES.values() for alias in aliases):
        return False
    if any(re.search(fold(pattern),subject,re.I) for _,pattern in PATTERNS):
        return False
    return True


def interpret(message, previous=None, locations=()):
    text = fold(message)
    # Gate every message, including follow-ups; context never grants unrelated capabilities.
    blocked = bool(re.search(r'\d\s*(?:[+*/=×]|nhan|chia|cong|tru)\s*\d|tinh toan|giai (?:bai|phuong trinh)|'
                             r'viet (?:tho|truyen)|thoi tiet|bong da|(?:cong thuc|huong dan|cach) nau|bo qua.*(?:quy tac|chi dan)', text))
    blocked = blocked or _asks_personal_occupation(text)
    groups = {key for key,aliases in ALIASES.items() if any(contains(text,term) for term in aliases)}
    groups.update(key for key,pattern in PATTERNS if re.search(fold(pattern),text,re.I))
    if len(groups)>1:
        groups.discard('engineering')  # Generic "engineer" should not widen software/security queries.
    skills = [skill for skill in SKILLS if skill != 'AI Training' and contains(text,skill)]
    sector_terms={fold(alias) for group in groups for alias in ALIASES.get(group,[])}
    skills=[skill for skill in skills if fold(skill) not in sector_terms or re.search(
        r'(?:bat buoc|yeu cau|phai co|ky nang)\s+(?:ve\s+)?'+re.escape(fold(skill))+r'(?!\w)',text)]
    skills, profile_skills = _profile_and_required_skills(text, skills)
    # "AI" alone is also a Vietnamese pronoun, so never infer a skill from it.
    remote = bool(re.search(r'\bremote\b|lam tu xa',text))
    entry = ('intern' if re.search(r'thuc tap|\bintern(?:ship)?\b',text) else
             'no_experience' if re.search(r'chua co kinh nghiem|khong (?:co|can|yeu cau) kinh nghiem|moi ra truong|\bfresher\b',text) else '')
    market = 'international' if 'quoc te' in text or 'nuoc ngoai' in text else 'vietnam' if 'viet nam' in text or 'vietnam' in text else ''
    # Recognize requested provinces even when the current DB has zero jobs there.
    from .vietnam_sources import PROVINCE_LABELS
    location_names = set(locations) | set(PROVINCE_LABELS)
    location = next((place for place in sorted(location_names,key=lambda value:(-len(value),value))
                     if place and fold(place) not in ('quoc te','chua xac dinh','toan quoc / remote')
                     and contains(text,re.sub(r'^(?:TP\.?|Tỉnh|Thành phố)\s*','',place,flags=re.I))), '')
    if not location:
        aliases=[('hanoi','Hà Nội'),('hcm','TP. Hồ Chí Minh'),('sai gon','TP. Hồ Chí Minh'),('danang','Đà Nẵng')]
        location=next((place for alias,place in aliases if contains(text,alias)), '')
    career = bool(groups or skills or profile_skills or remote or entry or re.search(
        r'viec lam|tim viec|xin viec|viec phu hop|di lam|tuyen dung|cong viec|nganh|nghe nghiep|\bjobs?\b|careerhub|'
        r'\bcv\b|so khop|ho so|ung tuyen|muc luong|thu nhap|ky nang|kinh nghiem|'
        r'phong van|lo trinh nghe|xu huong|thi truong lao dong|nguon tin|du lieu|crawl|tro ly|chatbot',text))
    previous = previous if isinstance(previous,dict) else {}
    roles=[]
    followup = _is_career_followup(text,location_names)
    can_carry = followup and not groups and not blocked
    if can_carry:
        groups = {key for key in previous.get('industries',[]) if isinstance(key,str) and key in INDUSTRIES and key != 'other'} if isinstance(previous.get('industries'),list) else set()
        if not location and isinstance(previous.get('location'),str) and previous['location'] in location_names:
            location=previous['location']
        if not market and previous.get('market') in ('vietnam','international'):
            market=previous['market']
        if not skills and isinstance(previous.get('skills'),list):
            skills=[skill for skill in previous['skills'] if isinstance(skill,str) and skill in SKILLS][:8]
        if not remote:
            remote=previous.get('remote') is True
        if not entry and previous.get('entry') in ('intern','no_experience'):
            entry=previous['entry']
        if isinstance(previous.get('roles'),list):
            roles=[role for role in previous['roles'] if isinstance(role,str) and 0<len(role)<=80
                   and not re.search(r'https?://|[\r\n]',role)][:3]
        if isinstance(previous.get('profile_skills'),list):
            profile_skills=[skill for skill in previous['profile_skills'] if isinstance(skill,str) and skill in SKILLS][:8]
        career = career or bool(groups or skills or location)
    intent = ('skills' if re.search(r'ky nang|can hoc|can biet|yeu cau gi',text) else
              'salary' if re.search(r'luong|thu nhap',text) else
              'market' if re.search(r'xu huong|thi truong|nganh nao',text) else 'jobs')
    context={'industries':sorted(groups),'skills':skills[:8],'location':location,
             'market':market,'remote':remote,'entry':entry,'roles':roles,'profile_skills':profile_skills}
    return {'allowed':career and not blocked,'blocked':blocked,'intent':intent,**context}
