"""Explainable CV evidence coverage; no hiring prediction or demographic grading."""
import math
import re
from datetime import datetime,timezone
from collections import Counter
from functools import lru_cache

from .cv_knowledge import CERTIFICATES, PATTERNS, RELATED, TERMS, clauses, fold, mentions
from .industries import INDUSTRIES, PATTERNS as INDUSTRY_PATTERNS, classify

VERSION='cv-evidence-v1'
METHOD_NOTE=('Điểm phản ánh thông tin CV đáp ứng các tiêu chí nhận diện trong tin, không phải xác suất trúng tuyển. '
             'Thông tin chưa nêu không đồng nghĩa bạn không có năng lực. Chứng chỉ và kinh nghiệm đều do CV tự khai.')
PREFERRED=re.compile(r'uu tien|loi the|khuyen khich|preferred|nice to have|desirable|\ba plus\b|optional')
MANDATORY=re.compile(r'bat buoc|toi thieu|must have|mandatory|required|at least')
PROTECTED=re.compile(r'gioi tinh|nam/nu|nu/nam|do tuoi|tuoi tu|hon nhan|ket hon|ngoai hinh|chieu cao|can nang|ton giao|dan toc|gender|marital|\bage\s*(?:[>=:]|\d)')
ADJACENT={'cybersecurity':{'it'},'it':{'cybersecurity','ai_training'},'finance':{'banking_insurance'},
          'banking_insurance':{'finance'},'design':{'marketing'},'marketing':{'design','sales'},
          'hospitality':{'tourism','retail'},'tourism':{'hospitality'},'logistics':{'manufacturing'},
          'manufacturing':{'engineering','logistics'},'engineering':{'manufacturing','energy'},
          'energy':{'engineering'},'admin_hr':{'legal'},'legal':{'admin_hr'}}

# A broad IT category alone cannot distinguish developers from product managers
# or system administrators. Only constrain a role the CV explicitly targets.
TECH_ROLES=[
    ('security',r'pentest|penetration test|cyber|information security|an toan thong tin|an ninh mang|bao mat|security (?:engineer|analyst|architect)|soc analyst'),
    ('data',r'data (?:scientist|engineer|analyst)|machine learning|ky su du lieu|khoa hoc du lieu|phan tich du lieu'),
    ('product',r'product (?:manager|owner)|quan ly san pham|giam doc san pham'),
    ('project',r'project (?:manager|lead)|projekt(?:manager|leiter)|quan ly du an'),
    ('infrastructure',r'systemadministrator|systemadministration|sysadmin|it[ -]admin|it[ -]support|system (?:administrator|engineer)|network (?:administrator|engineer)|cloud engineer|platform engineer|quan tri (?:he thong|mang)|devops|\bsre\b'),
    ('software',r'developer|software (?:engineer|development)|lap trinh|phat trien phan mem|back[ -]?end|front[ -]?end|full[ -]?stack'),
]


def tech_role(text):
    value=fold(text)
    return next((role for role,pattern in TECH_ROLES if re.search(pattern,value)),None)


def cv_industry(text):
    value=fold(text); generic=False
    for industry,pattern in INDUSTRY_PATTERNS:
        if re.search(fold(pattern),value,re.I):
            if industry=='engineering':generic=True;continue
            return industry
    return 'engineering' if generic else 'other'


def years(text):
    values=[]
    no_experience=False
    for line in clauses(text):
        value=fold(line)
        if re.fullmatch(r'(?:toi )?(?:chua co|khong co|khong yeu cau|khong can) kinh nghiem(?: lam viec)?[.!?]?|no (?:work )?experience[.!?]?',value):no_experience=True
        for match in re.finditer(r'(?<!\d)(\d{1,2}(?:[.,]\d)?)\s*(?:[-–]\s*\d{1,2})?\s*\+?\s*(?:nam|years?)\b',value):
            context=value[max(0,match.start()-45):match.end()+60]
            before=value[max(0,match.start()-40):match.start()]
            if re.search(r'khong (?:co|yeu cau|can)|chua co|not|no ',before):continue
            if re.search(r'kinh nghiem|experience|worked|lam viec',context):
                values.append(float(match[1].replace(',','.')))
    return max(values) if values else 0.0 if no_experience else None


def dated_experience(text):
    """Month precision only, in the work section; never count education dates."""
    active=False; intervals=[]; now=datetime.now(timezone.utc)
    pattern=re.compile(r'(?<!\d)(0?[1-9]|1[0-2])[/.-]((?:19|20)\d{2})\s*[-–—]\s*(?:(0?[1-9]|1[0-2])[/.-]((?:19|20)\d{2})|(present|current|nay|hien tai))\b')
    for line in text.splitlines():
        value=fold(line)
        if re.match(r'\s*(?:kinh nghiem|work experience|employment|professional experience)\b',value):active=True
        if re.match(r'\s*(?:hoc van|education|du an|projects?|ky nang|skills|chung chi|certifications?)\b',value):active=False
        if not active:continue
        for hit in pattern.finditer(value):
            start=int(hit[2])*12+int(hit[1])-1
            end=(int(hit[4])*12+int(hit[3]) if hit[4] else now.year*12+now.month)
            if start<end<=now.year*12+now.month:intervals.append((start,end))
    merged=[]
    for start,end in sorted(intervals):
        if merged and start<=merged[-1][1]:merged[-1]=(merged[-1][0],max(end,merged[-1][1]))
        else:merged.append((start,end))
    return round(sum(end-start for start,end in merged)/12,1) if merged else None


def certificate_level(label,text):
    if label not in ('IELTS','TOEIC'):return None
    match=re.search(r'\b'+label.casefold()+r'\s*(?:(?:academic|general|band|score|overall|tu|minimum|at least)\s*)*[>=:]*\s*(\d{1,3}(?:[.,]\d)?)',fold(text))
    if not match:return None
    value=float(match[1].replace(',','.'))
    return value if (0<=value<=9 if label=='IELTS' else 10<=value<=990) else None


def profile(text):
    extracted=mentions(text)
    weights=Counter()
    for label,item in extracted.items():
        group=TERMS[label][1]
        if group and item['status']=='declared':weights[group]+=1
    explicit=cv_industry(text[:600])
    if explicit!='other':weights[explicit]+=4
    groups=[key for key,value in weights.most_common() if value>0]
    target='other'; target_role=None
    for line in clauses(text)[:6]:
        if len(line)>180 or re.match(r'ky nang|skills|chung chi|certif|lien he|contact',fold(line)) or '@' in line:continue
        if not re.search(r'muc tieu|ung tuyen|vi tri|career|objective|sinh vien|ky su|engineer|developer|analyst|accountant|ke toan|kiem toan|giao vien|giang vien|nurse|bac si|dieu duong|designer|nhan vien|chuyen vien|truong (?:nhom|phong)',fold(line)):continue
        target_role=tech_role(line) or target_role
        guess=cv_industry(line)
        if guess not in ('other','engineering'):
            target=guess;break
    explicit_years=years(text)
    return {'mentions':extracted,'industries':groups,'years':explicit_years if explicit_years is not None else dated_experience(text),
            'target_industry':target,
            'target_role':target_role,
            'entry':bool(re.search(r'sinh vien|thuc tap|fresher|new graduate|student',fold(text[:1000]))),
            'text':text}


def review(p):
    text=p['text']; normalized=fold(text)
    declared=[s for s,v in p['mentions'].items() if v['status']=='declared']
    certifications=[{'name':s,'status':v['status'],'evidence':v['evidence']}
                    for s,v in p['mentions'].items() if s in CERTIFICATES and v['status']!='negated']
    practice=[s for s,v in p['mentions'].items() if v['practice'] and v['status']=='declared' and s not in CERTIFICATES]
    contact=bool(re.search(r'[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}|(?<!\d)(?:\+84|0)[\d .-]{8,13}\d',text))
    quantified=bool(re.search(r'(?:giam|tang|dat|cai thien|reduced|increased|improved|achieved)[^.\n]{0,100}\d+\s*(?:%|khach hang|users|nguoi|trieu|ty|hours|gio)',normalized))
    education=bool(re.search(r'hoc van|dai hoc|cao dang|cu nhan|tot nghiep|bachelor|university|education|sinh vien',normalized))
    experience=bool(practice or re.search(r'du an|kinh nghiem|experience|projects?|employment',normalized))
    strengths=[]; improvements=[]
    if declared:strengths.append(f'Nhận diện {len(declared)} kỹ năng/chứng chỉ đã nêu, sau khi gộp các cách viết tương đương.')
    if practice:strengths.append('Có mô tả thực hành liên quan: '+', '.join(practice[:5])+'. Cần đối chiếu vai trò và kết quả khi trao đổi.')
    else:improvements.append('Thêm một ví dụ công việc hoặc dự án: bạn làm gì, dùng kỹ năng nào, tạo ra kết quả gì.')
    if any(c['status']=='declared' for c in certifications):strengths.append('Có chứng chỉ tự khai; nên ghi đơn vị cấp, thời điểm và tình trạng hiệu lực.')
    if quantified:strengths.append('Có kết quả định lượng giúp người đọc đối chiếu đóng góp.')
    else:improvements.append('Nếu có số liệu thật, bổ sung kết quả như thời gian tiết kiệm, lỗi xử lý hoặc quy mô công việc; không cần tự tạo số liệu.')
    if p['years'] is None:improvements.append('Làm rõ thời gian và loại kinh nghiệm: công việc, thực tập hay dự án học tập; hệ thống chưa xác định được số năm.')
    if not contact:improvements.append('Bản nội dung chưa thấy email hoặc số điện thoại liên hệ. Nếu chỉ đang thử một đoạn CV, có thể bỏ qua mục này.')
    if not education:improvements.append('Bổ sung học vấn hoặc chương trình đào tạo liên quan nếu có.')
    if len(text.strip())<300:improvements.insert(0,'Nội dung đang khá ngắn; nhận xét chỉ áp dụng cho đoạn đã cung cấp, chưa phải toàn bộ CV.')
    return {'summary':'Có cơ sở để đối chiếu theo từng yêu cầu; thông tin tự khai cần được xác minh.' if declared else
            'Chưa nhận diện đủ kỹ năng trong danh mục. Hãy bổ sung vai trò, công việc hoặc dự án cụ thể.',
            'strengths':strengths[:4],'improvements':improvements[:5],
            'sections':[{'label':'Liên hệ','present':contact},{'label':'Học vấn/đào tạo','present':education},
                        {'label':'Kinh nghiệm/dự án','present':experience},{'label':'Kỹ năng nhận diện','present':bool(declared)}],
            'certificates':certifications,'experience_years':p['years'],
            'scope':'Nhận xét nội dung và mức rõ ràng; không chấm ngoại hình, tuổi, giới tính hoặc giá trị của ứng viên.'}


def _items(value):
    return [str(v)[:2000] for v in value[:60] if isinstance(v,str)] if isinstance(value,list) else []


@lru_cache(maxsize=4096)
def _requirements(title,requirements,tags,description):
    rows={}
    # Prefer the actual requirement section; skills tags can include tools that
    # appear only in benefits, company boilerplate or another section.
    lines=[part for line in requirements for part in clauses(line)] if requirements else clauses(description)
    if not requirements:
        lines+=list(tags)
    for line in lines:
        normalized=fold(line)
        if PROTECTED.search(normalized):continue
        if re.search(r'khong (?:bat buoc|yeu cau)\b|not required',normalized) and not re.search(r'kinh nghiem|experience',normalized):
            continue
        found=mentions(line)
        qualification=bool(re.search(r'tot nghiep|bang dai hoc|bang cu nhan|bachelor|master.?s degree|chung chi hanh nghe|practi[cs]e licen[cs]e|licensed',normalized))
        if requirements and (qualification or (not found and len(line)>12 and years(line) is None
                                               and not re.search(r'khong (?:yeu cau|can) kinh nghiem|no experience',normalized))):
            rows['context:'+normalized]={'requirement':line[:95],'kind':'context',
                'importance':'required' if MANDATORY.search(normalized) or qualification else 'listed',
                'weight':2 if MANDATORY.search(normalized) or qualification else 1,'job_evidence':line[:240]}
        alternative=bool(re.search(r'\b(?:hoac|or)\b',normalized) and not re.search(r'\b(?:va|and)\b',normalized) and len(found)>1)
        # A whole no-experience requirement is neutral, not a missing skill.
        for label,item in found.items():
            if item['status']=='negated':continue
            importance='preferred' if PREFERRED.search(normalized) else 'required' if MANDATORY.search(normalized) else 'listed'
            weight={'preferred':.5,'listed':1,'required':2}[importance]
            record={'requirement':label,'kind':'certificate' if label in CERTIFICATES else 'skill',
                    'importance':importance,'weight':weight,'job_evidence':line[:240]}
            level=certificate_level(label,line)
            if level is not None:record['minimum_level']=level
            if alternative:record['alternative_group']=tuple(found)
            if label not in rows or rows[label]['weight']<weight:rows[label]=record
    # Unknown tags remain literal, labelled criteria; do not invent a synonym.
    if not requirements:
        for tag in tags:
            if len(tag.strip())>=2 and not mentions(tag):
                rows.setdefault(tag,{'requirement':tag,'kind':'skill','importance':'listed','weight':1,'job_evidence':tag[:240]})
    required_years=years('\n'.join(requirements) if requirements else description)
    if required_years is not None and required_years>0:
        rows['experience']={'requirement':f'{required_years:g} năm kinh nghiệm','kind':'experience',
                            'importance':'required','weight':2,'years':required_years,'job_evidence':'Theo phần yêu cầu kinh nghiệm của tin.'}
    elif re.search(r'\bsenior\b|\blead\b|\bhead of\b|truong (?:nhom|phong|bo phan)',fold(title)):
        rows['seniority']={'requirement':'Kinh nghiệm ở cấp senior/lead/quản lý','kind':'seniority',
                           'importance':'required','weight':2,'job_evidence':title[:240]}
    return tuple(rows.values())


def evaluate_job(p,job):
    criteria=_requirements(str(job.get('title','')),tuple(_items(job.get('requirements'))),
                           tuple(_items(job.get('skills'))),str(job.get('description',''))[:10000])
    assessed=[]
    for original in criteria:
        item=dict(original); label=item['requirement']; evidence=None; coverage=0.0; status='unconfirmed'
        reason='Chưa thấy thông tin tương ứng trong phần CV đã cung cấp; cần hỏi thêm, không kết luận bạn không có kỹ năng.'
        if item['kind']=='context':
            reason='Yêu cầu này chưa được bộ quy tắc tự đánh giá đầy đủ; cần đối chiếu thủ công với CV, không tự coi là đã đáp ứng.'
        elif item['kind']=='seniority':
            reason='Tiêu đề tin nêu cấp senior/lead/quản lý; CV cần làm rõ vai trò và phạm vi trách nhiệm tương ứng.'
            if re.search(r'\bsenior\b|\blead\b|\bhead of\b|truong (?:nhom|phong|bo phan)',fold(p['text'])):
                coverage=1;status='matched';reason='CV tự nêu vai trò senior/lead/quản lý; cần xác nhận có cùng lĩnh vực và trách nhiệm.'
        elif item['kind']=='experience':
            if p['years'] is not None:
                coverage=min(1,p['years']/item['years']); status='matched' if coverage==1 else 'partial'
                reason=f'CV tự nêu {p["years"]:g} năm; tin nêu {item["years"]:g} năm. Cần xác nhận kinh nghiệm có cùng lĩnh vực.'
        else:
            evidence=p['mentions'].get(label)
            if evidence and evidence['status']=='declared':
                coverage=1;status='matched'
                reason=('CV nêu cùng kỹ năng, đã chuẩn hóa tên gọi/viết tắt. ' if item['kind']=='skill' else 'CV tự khai chứng chỉ này. ')
                reason+='Có mô tả thực hành; chưa xác minh độc lập.' if evidence['practice'] and item['kind']=='skill' else 'Cần xác nhận mức độ hoặc hiệu lực khi ứng tuyển.'
                if 'minimum_level' in item:
                    value=certificate_level(label,evidence['evidence'])
                    if value is None:
                        coverage=0;status='unconfirmed';reason=f'CV có nêu {label} nhưng chưa rõ điểm; tin yêu cầu tối thiểu {item["minimum_level"]:g}.'
                    elif value<item['minimum_level']:
                        coverage=.5;status='partial';reason=f'CV tự nêu {label} {value:g}, thấp hơn mức {item["minimum_level"]:g} trong tin; chưa đáp ứng ngưỡng điểm này.'
                    else:
                        reason=f'CV tự nêu {label} {value:g}, đạt/vượt mức {item["minimum_level"]:g} trong tin; cần xác minh chứng chỉ và hiệu lực.'
            elif evidence and evidence['status']=='in_progress':
                coverage=.25;status='in_progress';reason='CV ghi đang học/chuẩn bị; chưa coi là đã thành thạo hoặc đã có chứng chỉ.'
            elif evidence and evidence['status']=='negated':
                status='not_claimed';reason='CV có câu phủ định/chưa có kinh nghiệm với tiêu chí này; không tính là đáp ứng.'
            else:
                support=[(weight,p['mentions'][skill]) for skill,weight in RELATED.get(label,{}).items()
                         if skill in p['mentions'] and p['mentions'][skill]['status']=='declared']
                if support:
                    coverage,evidence=max(support,key=lambda pair:pair[0]);status='related'
                    reason=f'Có kiến thức liên quan từ {evidence["skill"]}; chỉ ghi nhận một phần, không coi là thay thế trực tiếp.'
                    if item['kind']=='certificate':reason+=' Yêu cầu đích danh chứng chỉ vẫn cần nhà tuyển dụng xác nhận.'
                elif label not in TERMS:
                    for line in clauses(p['text']):
                        if re.search(r'(?<!\w)'+re.escape(fold(label))+r'(?!\w)',fold(line)):
                            # Unsupported terminology cannot safely infer negation.
                            if re.search(r'\b(?:chua|khong|no|not|never|without)\b',fold(line)):continue
                            coverage=1;status='matched';evidence={'skill':label,'evidence':line[:240]}
                            reason='Cùng thuật ngữ ngoài danh mục; chưa suy diễn tương đương sang kỹ năng khác.';break
        item.update(status=status,coverage=round(coverage,2),reason=reason,
                    cv_evidence=evidence['evidence'] if evidence else '',
                    supported_by=evidence.get('skill') if evidence else None)
        assessed.append(item)
    grouped=[]; seen=set()
    for item in assessed:
        group=item.get('alternative_group')
        if not group:grouped.append(item);continue
        if group in seen:continue
        seen.add(group)
        best=dict(max((v for v in assessed if v.get('alternative_group')==group),key=lambda v:v['coverage']))
        best['requirement']=' hoặc '.join(group)
        best['reason']='Tin cho phép một trong các lựa chọn. '+best['reason']
        grouped.append(best)
    assessed=grouped
    total=sum(item['weight'] for item in assessed)
    score=round(100*sum(item['weight']*item['coverage'] for item in assessed)/total) if total else None
    job_group=job.get('industry') or classify(str(job.get('title','')))
    if not job.get('industry') and job_group in ('engineering','other'):
        groups=Counter(TERMS[c['requirement']][1] for c in assessed if c['requirement'] in TERMS and TERMS[c['requirement']][1])
        if groups:job_group=groups.most_common(1)[0][0]
    related_group=job_group in p['industries']
    strong_matches=[item for item in assessed if item['coverage']>=.35 and TERMS.get(item['requirement'],('', ''))[1]]
    candidate=bool(total and score>=35 and (related_group or len(strong_matches)>=2))
    role=tech_role(job.get('title',''))
    if p.get('target_role') and role and role!=p['target_role']:
        candidate=False
    if p['target_industry']!='other' and job_group!='other' and job_group not in {p['target_industry'],*ADJACENT.get(p['target_industry'],set())}:
        candidate=False
    if p['entry'] and (p['years'] is None or p['years']<1) and (
        re.search(r'\bsenior\b|\blead\b|\bhead of\b|truong (?:nhom|phong|bo phan)',fold(job.get('title','')))
        or any(c.get('years',0)>=3 for c in assessed)):
        candidate=False
    matched=[item['requirement'] for item in assessed if item['status']=='matched' and item['kind'] not in ('experience','seniority')]
    related=[item['requirement'] for item in assessed if item['status']=='related']
    missing=[item['requirement'] for item in assessed if item['status'] in ('unconfirmed','not_claimed','in_progress','partial')]
    observed=sum(item['status'] not in ('unconfirmed',) for item in assessed)
    confidence='low' if len(assessed)<3 or observed<2 or len(p['text'])<300 or not any(v['practice'] for v in p['mentions'].values()) else 'moderate'
    return {**job,'match_score':score,'matched_skills':matched,'related_skills':related,'missing_skills':missing,
            'criteria':assessed,'criteria_count':len(assessed),'confidence':confidence,
            'additional_skills':[s for s,v in p['mentions'].items() if v['status']=='declared' and s not in {c['requirement'] for c in assessed}],
            '_candidate':candidate,'_same_group':related_group}


def assess(cv_text,jobs,semantic_scores=None):
    p=profile(cv_text); scores=semantic_scores or {}
    rated=[evaluate_job(p,job) for job in jobs]
    candidates=[job for job in rated if job['_candidate']]
    for job in candidates:
        value=scores.get(job.get('id'))
        job['semantic_similarity']=round(value*100) if isinstance(value,(int,float)) and not isinstance(value,bool) and math.isfinite(value) and 0<=value<=1 else None
    candidates.sort(key=lambda j:(j['match_score'],j['_same_group'],j.get('semantic_similarity') or 0),reverse=True)
    selected=candidates[:5]
    for job in selected:
        job.pop('_candidate',None);job.pop('_same_group',None)
    detected=[s for s,v in p['mentions'].items() if v['status']=='declared' and s not in CERTIFICATES]
    highest=selected[0]['match_score'] if selected else None
    advice=(f'Tin phù hợp nhất có {highest}% mức đáp ứng theo các tiêu chí đã nhận diện. Xem bằng chứng và phần cần làm rõ bên dưới.'
            if selected else 'Chưa có tin đủ liên quan để gợi ý từ nội dung CV này. Nhận xét CV vẫn có bên dưới; kết quả không kết luận về năng lực của bạn.')
    return {'assessment_version':VERSION,'score':highest,'skills_detected':detected,
            'missing_skills':selected[0]['missing_skills'][:8] if selected else [],
            'advice':advice,'method_note':METHOD_NOTE,'matched_jobs':selected,
            'engine':'local_evidence','jobs_compared':len(jobs),'review':review(p),
            'candidate_job_ids':[job.get('id') for job in candidates[:40] if isinstance(job.get('id'),int)],
            'industries_detected':[INDUSTRIES[key] for key in p['industries']]}
