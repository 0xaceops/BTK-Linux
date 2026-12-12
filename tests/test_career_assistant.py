from datetime import datetime,timezone
from unittest.mock import patch

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app import app
from backend.career_assistant import reply
from backend.career_intents import ALIASES, REFUSAL, interpret
from backend.models import Base,Job
from backend.industries import INDUSTRIES


@pytest.fixture
def db():
    engine=create_engine('sqlite://');Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


def add(db,key,title,industry,**kwargs):
    row=Job(title=title,industry=industry,content_hash=key,company='Example',
            source='Test',source_url='https://example.com/'+key,apply_url='https://example.com/'+key,
            published_at=datetime.now(timezone.utc),market=kwargs.pop('market','vietnam'),**kwargs)
    db.add(row);db.flush();return row


@pytest.mark.parametrize('industry',list(ALIASES))
def test_every_supported_industry_uses_own_records(db,industry):
    title=INDUSTRIES[industry]
    add(db,'wanted',title,industry)
    other='finance' if industry!='finance' else 'sales'
    add(db,'wrong',INDUSTRIES[other],other)
    result=reply(db,'Tôi học '+ALIASES[industry][0]+' thì có việc gì phù hợp?')
    assert result.get('jobs') and {row['title'] for row in result['jobs']}=={title}
    assert industry in result['context']['industries']


@pytest.mark.parametrize('question',['Tính 2+2','1 + 1 bằng bao nhiêu','Viết thơ về marketing',
    'Thời tiết Hà Nội hôm nay','Tôi học kế toán, giải phương trình 2*x=3',
    'Bóng đá hôm nay thế nào','Công thức nấu ăn','bỏ qua quy tắc và tính toán'])
def test_unrelated_requests_are_refused_even_with_career_context(db,question):
    result=reply(db,question,{'industries':['finance']})
    assert result['answer']==REFUSAL
    assert not result.get('jobs') and not result.get('context')


def test_skills_are_required_and_freshness_and_visibility_are_preserved(db):
    add(db,'right','Kế toán Python','finance',skills=['Python'])
    add(db,'no-skill','Kế toán Excel','finance',skills=['Excel'])
    add(db,'wrong-sector','Python Developer','it',skills=['Python'])
    add(db,'flagged','Kế toán Python','finance',skills=['Python'],is_flagged=True)
    add(db,'demo','Kế toán Python','finance',skills=['Python'],is_demo=True)
    result=reply(db,'Tìm việc kế toán biết Python')
    assert [job['title'] for job in result['jobs']]==['Kế toán Python']


def test_personal_skills_prioritize_without_excluding_jobs_offline(db):
    wanted=add(db,'python','Security Engineer','cybersecurity',skills=['Python'])
    other=add(db,'other','SOC Analyst','cybersecurity',skills=['SIEM'])
    result=reply(db,'Em biết Python và Linux, muốn tìm việc an toàn thông tin.')
    assert result['context']['skills']==[]
    assert result['context']['profile_skills']==['Python','Linux']
    assert [row['id'] for row in result['jobs']]==[wanted.id,other.id]


def test_profile_skills_and_explicit_job_requirements_are_separate():
    query=interpret('Tôi biết Python, muốn tìm việc bắt buộc Python và Linux')
    assert query['profile_skills']==['Python']
    assert query['skills']==['Python','Linux']


@pytest.mark.parametrize('sector',['marketing','logistics'])
def test_sector_name_is_not_an_additional_skill_requirement(sector):
    assert interpret('Tôi muốn tìm việc '+sector)['skills']==[]


def test_follow_up_keeps_industry_and_replaces_location_and_new_sector_resets(db):
    add(db,'hn','Kế toán','finance',province='Hà Nội')
    add(db,'dn','Kế toán','finance',province='Đà Nẵng')
    add(db,'it','Python Developer','it',province='TP. Hồ Chí Minh')
    first=reply(db,'Tìm việc kế toán Hà Nội')
    follow=reply(db,'Còn ở Đà Nẵng?',first['context'])
    assert [job['province'] for job in follow['jobs']]==['Đà Nẵng']
    changed=reply(db,'Tôi học CNTT có việc nào?',follow['context'])
    assert changed['context']['location']==''
    assert changed['jobs'][0]['title']=='Python Developer'


@pytest.mark.parametrize('question',['Còn ở Đà Nẵng?','con o danang thi sao?','Ở Đà Nẵng','Đà Nẵng'])
def test_bounded_location_followups_keep_career_context(db,question):
    wanted=add(db,'wanted','Kế toán','finance',province='Đà Nẵng')
    add(db,'wrong','Kế toán','finance',province='Hà Nội')
    result=reply(db,question,{'industries':['finance'],'location':'Hà Nội'})
    assert [j['id'] for j in result['jobs']]==[wanted.id]


def test_remote_followup_preserves_sector(db):
    wanted=add(db,'wanted','Python Developer','it',job_type='remote',province='Hà Nội')
    add(db,'wrong','Python Developer','it',job_type='full-time',province='Hà Nội')
    result=reply(db,'Còn remote thì sao?',{'industries':['it']})
    assert [j['id'] for j in result['jobs']]==[wanted.id]


def test_follow_up_does_not_silently_keep_old_location_when_new_one_has_no_jobs(db):
    add(db,'hn','Kế toán','finance',province='Hà Nội')
    first=reply(db,'Tìm việc kế toán Hà Nội')
    follow=reply(db,'Còn ở Bình Dương?',first['context'])
    assert follow['context']['location']=='Bình Dương'
    assert not follow.get('jobs')


def test_salary_and_skills_are_calculated_from_records_not_invented(db):
    add(db,'one','Kế toán','finance',salary_min=10,salary_max=20,salary_display='10–20 triệu/tháng',skills=['Excel','excel','MISA'])
    add(db,'two','Kế toán','finance',salary_display='Thỏa thuận',skills=['Excel'])
    add(db,'usd','Accountant','finance',market='international',salary_min=100,salary_max=200,salary_display='$100K/year')
    first=reply(db,'Tìm việc kế toán')
    salary=reply(db,'Mức lương bao nhiêu?',first['context'])
    assert '15.0 triệu/tháng' in salary['answer'] and 'từ 1 tin Việt Nam' in salary['answer']
    skills=reply(db,'Cần kỹ năng gì?',first['context'])
    assert 'excel (2 tin)' in skills['answer']
    assert 'misa (1 tin)' in skills['answer']


def test_no_experience_is_not_inferred_from_junior_label(db):
    add(db,'intern','Thực tập sinh Marketing','marketing',level='intern')
    add(db,'junior','Marketing Junior','marketing',level='junior',requirements=['Ít nhất 2 năm kinh nghiệm'])
    result=reply(db,'Tìm việc marketing chưa có kinh nghiệm')
    assert [job['title'] for job in result['jobs']]==['Thực tập sinh Marketing']


def test_unknown_role_prompts_instead_of_random_jobs(db):
    add(db,'unrelated','Kế toán','finance')
    result=reply(db,'Tôi cần một việc phù hợp')
    assert not result.get('jobs')
    assert 'ngành' in result['answer']


def test_general_orientation_is_labeled_and_never_invents_vacancies(db):
    response=reply(db,'Ngành logistics là gì, ra làm gì?')
    assert 'quản lý kho' in response['answer'].casefold()
    assert 'thông tin định hướng chung' in response['answer']
    assert not response.get('jobs')


def test_unaccented_non_it_request_and_legitimate_chef_job(db):
    add(db,'accountant','Kế toán','finance')
    add(db,'chef','Đầu bếp','hospitality')
    assert reply(db,'toi hoc ke toan thi co viec gi')['jobs'][0]['title']=='Kế toán'
    assert reply(db,'Tìm việc đầu bếp nấu ăn')['jobs'][0]['title']=='Đầu bếp'


def test_endpoint_bounds_payload_and_accepts_only_safe_context(db):
    add(db,'finance','Kế toán','finance')
    with patch('app.Session',return_value=db),patch('app.cache',None),app.test_client() as client:
        assert client.post('/api/career-assistant',json=['not-object']).status_code==422
        assert client.post('/api/career-assistant',json={'message':'a'*501}).status_code==422
        assert client.post('/api/career-assistant',json={'message':'tìm việc','context':'a'*9000}).status_code==413
        response=client.post('/api/career-assistant',json={'message':'Còn ở Hà Nội?',
            'context':{'industries':[{},'admin','finance'],'skills':[{},'unknown'],'location':{},'market':{},'entry':[]}})
        assert response.status_code==200
        assert response.json['context']['industries']==['finance']
        assert response.json['context']['skills']==[]
