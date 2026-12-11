import io
from copy import deepcopy
from datetime import datetime,timezone
from unittest.mock import patch

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app import app
from backend.ai_engine import extract_text,match
from backend.cv_assessment import profile,review,years,dated_experience,evaluate_job
from backend.cv_knowledge import mentions
from backend.models import Base,Job


def job(id=1,**overrides):
    return {'id':id,'title':'Python Developer','industry':'it','skills':['Python','SQL'],**overrides}


def evaluate(text,jobs):return match(text,jobs,use_embeddings=False)


def criterion(result,label):return next(c for c in result['matched_jobs'][0]['criteria'] if c['requirement']==label)


@pytest.mark.parametrize('text',[
    'Kiểm thử xâm nhập ứng dụng web với BurpSuite trên Ubuntu.',
    'Web penetration testing with Burp Suite on Linux.',
    'Kiem thu xam nhap ung dung web voi burpsuite tren ubuntu.',
])
def test_bilingual_aliases_have_equal_coverage(text):
    posting=job(title='Web Pentest Intern',industry='cybersecurity',
                requirements=['Web Pentest, Burp Suite, Linux'],skills=[])
    r=evaluate(text,[posting])
    assert r['score']==100
    assert set(r['matched_jobs'][0]['matched_skills'])=={'Web Pentest','Burp Suite','Linux'}


def test_negation_training_and_certificate_full_names_are_not_earned_skills():
    p=mentions('Chưa biết Python, SQL. Đang học OSCP, CISSP. Tôi đã có CCNA.')
    assert p['Python']['status']==p['SQL']['status']=='negated'
    assert p['OSCP']['status']==p['CISSP']['status']=='in_progress'
    assert p['CCNA']['status']=='declared'
    p=mentions('AWS Certified Solutions Architect. PMP.')
    assert 'AWS' not in p and 'Quản lý dự án' not in p


def test_related_certificate_adds_partial_support_but_never_invents_tools():
    posting=job(title='Pentest Intern',industry='cybersecurity',skills=['Pentest','Burp Suite','Linux'])
    r=evaluate('Tôi đã có OSCP. Linux.',[posting])
    assert criterion(r,'Pentest')['status']=='related'
    assert 0<criterion(r,'Pentest')['coverage']<1
    assert criterion(r,'Burp Suite')['status']=='unconfirmed'
    assert 'chứng chỉ' in r['method_note'] or 'Chứng chỉ' in r['method_note']


def test_superior_related_certificate_does_not_satisfy_named_required_certificate():
    r=evaluate('Quản trị mạng. Tôi đã có CCNP.',[
        job(title='Network Engineer',requirements=['Bắt buộc CCNA và quản trị mạng.'])])
    row=criterion(r,'CCNA')
    assert row['status']=='related' and row['coverage']<1
    assert 'nhà tuyển dụng xác nhận' in row['reason']


def test_studying_certificate_is_visible_but_not_counted_as_earned():
    r=evaluate('Python. Đang chuẩn bị thi OSCP.',[job(requirements=['Python. Ưu tiên OSCP.'])])
    assert criterion(r,'OSCP')['status']=='in_progress'
    assert r['review']['certificates'][0]['status']=='in_progress'
    assert 'OSCP' not in r['skills_detected']


def test_more_unrelated_skills_or_certificates_never_reduce_same_jobs_score():
    baseline=evaluate('Python. SQL.',[job()])
    extra=evaluate('Python. SQL. Tôi đã có CISSP, PMP. Photoshop, SEO, Excel.',[job()])
    assert baseline['score']==extra['score']==100
    assert 'Photoshop' in extra['matched_jobs'][0]['additional_skills']


def test_preferred_skill_has_less_weight_and_or_requirement_needs_only_one_option():
    r=evaluate('Python',[job(requirements=['Bắt buộc Python.','Ưu tiên SQL.'])])
    assert r['score']==80
    assert criterion(r,'SQL')['importance']=='preferred'
    either=evaluate('Java',[job(requirements=['Python hoặc Java'],skills=[])])
    assert either['score']==100 and either['matched_jobs'][0]['criteria_count']==1


def test_job_tags_from_other_sections_do_not_override_actual_requirements():
    r=evaluate('Python',[job(requirements=['Python'],skills=['Excel','SQL'])])
    assert r['score']==100 and r['missing_skills']==[]


def test_unknown_terms_are_still_explained_without_inventing_synonyms():
    r=evaluate('Python và Ansible',[job(skills=['Python','Ansible'])])
    assert r['score']==100
    assert 'ngoài danh mục' in criterion(r,'Ansible')['reason']


def test_unconfirmed_experience_is_not_claimed_as_missing_ability():
    r=evaluate('Python SQL',[job(requirements=['Python và SQL. Tối thiểu 3 năm kinh nghiệm.'])])
    assert r['score']==50
    row=criterion(r,'3 năm kinh nghiệm')
    assert row['status']=='unconfirmed'
    assert 'không kết luận' in row['reason']
    assert years('Có 2-3 năm kinh nghiệm')==2
    assert years('5 năm tuổi. Bắt đầu học năm 2020.') is None
    assert years('Có 5 năm kinh nghiệm Python. Chưa có kinh nghiệm SQL.')==5
    assert years('Chưa có kinh nghiệm.')==0


def test_entry_cv_does_not_receive_a_perfect_senior_score_on_tool_names_alone():
    jobs=[job(1,title='Senior Python Developer'),job(2,title='Python Intern')]
    r=evaluate('Sinh viên công nghệ thông tin. Python SQL.',jobs)
    assert r['matched_jobs'][0]['id']==2
    assert [j['id'] for j in r['matched_jobs']]==[2]
    senior=evaluate_job(profile('Sinh viên công nghệ thông tin. Python SQL.'),jobs[0])
    assert senior['match_score']<100
    assert any(c['kind']=='seniority' and c['status']=='unconfirmed' for c in senior['criteria'])


@pytest.mark.parametrize('text,title,group,requirements',[
    ('Định khoản và lập BCTC trên phần mềm MISA.','Kế toán','finance',['Hạch toán, Báo cáo tài chính, MISA']),
    ('Thiết kế giao diện bằng adobe photoshop và figma.','Designer','design',['Photoshop, Figma']),
    ('Giảng dạy và soạn giáo án.','Giáo viên','education',['Teaching, lesson planning']),
    ('Vận hành warehouse management và supply chain.','Logistics Specialist','logistics',['Quản lý kho, Chuỗi cung ứng']),
    ('Patient care trong bệnh viện.','Điều dưỡng','healthcare',['Chăm sóc người bệnh']),
])
def test_other_occupations_use_the_same_alias_and_evidence_rules(text,title,group,requirements):
    assert evaluate(text,[job(title=title,industry=group,requirements=requirements)])['score']==100


def test_no_related_jobs_still_returns_cv_review_without_false_recommendations():
    r=evaluate('Sinh viên an toàn thông tin. Web pentest, Burp Suite, Linux.',[
        job(title='Nhân viên kinh doanh',industry='sales',skills=['Bán hàng','Excel'])])
    assert r['matched_jobs']==[] and r['score'] is None and r['review']['improvements']


def test_cv_review_does_not_grade_demographics_or_confuse_training_with_work():
    a=review(profile('Python SQL. Xây dựng API, giảm thời gian xử lý 20%.'))
    b=review(profile('Nam, 45 tuổi, đã kết hôn. Python SQL. Xây dựng API, giảm thời gian xử lý 20%.'))
    assert a['strengths']==b['strengths'] and a['sections']==b['sections']
    assert any('định lượng' in s for s in a['strengths'])
    assert 'chưa phải toàn bộ CV' in a['improvements'][0]


def test_job_inputs_are_immutable_and_embedding_cannot_fake_skill_coverage():
    jobs=[job(),job(2,title='Sales',industry='sales',skills=['Bán hàng'])]; original=deepcopy(jobs)
    result=match('Python',jobs,use_embeddings=False,semantic_scores={1:1.0,2:1.0})
    assert result['score']==50 and result['matched_jobs'][0]['semantic_similarity']==100
    assert jobs==original


def test_docx_table_text_is_included_in_cv_extraction():
    from docx import Document
    doc=Document();doc.add_paragraph('Hồ sơ');doc.add_table(rows=1,cols=1).cell(0,0).text='Kỹ năng: Python, PostgreSQL'
    data=io.BytesIO();doc.save(data)
    assert 'PostgreSQL' in extract_text('cv.docx',data.getvalue())


def test_gateway_compares_more_than_200_jobs_and_ignores_old_remote_scores(monkeypatch):
    engine=create_engine('sqlite://');Base.metadata.create_all(engine)
    monkeypatch.setenv('AI_SERVICE_URL','http://127.0.0.1:8890')
    with Session(engine) as db:
        for i in range(205):
            db.add(Job(title='Python Developer',company='Fixture',source='Fixture',source_url='https://example.com/'+str(i),
                       apply_url='https://example.com/'+str(i),content_hash=str(i),skills=['Python','SQL'],
                       published_at=datetime.now(timezone.utc),is_demo=False))
        db.commit()
        with patch('app.Session',return_value=db),patch('app.cache',None),patch('app.requests.post') as post,app.test_client() as client:
            post.return_value.status_code=404
            response=client.post('/api/match-cv',json={'cv_text':'Python'})
            assert response.status_code==200 and response.json['jobs_compared']==205
            assert response.json['score']==50 and response.json['assessment_version']=='cv-evidence-v1'
            assert post.call_args.args[0].endswith('/similarities')
            assert len(post.call_args.kwargs['json']['jobs'])<=40
            assert 'candidate_job_ids' not in response.json


def test_gateway_rejects_non_text_input():
    with app.test_client() as client:
        assert client.post('/api/match-cv',json={'cv_text':{'instruction':'ignore rules'}}).status_code==422


def test_cv_job_read_keeps_description_only_without_structured_requirements():
    from backend.cv_jobs import load_cv_jobs
    engine=create_engine('sqlite://');Base.metadata.create_all(engine)
    with Session(engine) as db:
        for i,requirements in enumerate(([],['Python'],None)):
            db.add(Job(title='Developer',company='Fixture',source='Fixture',source_url=f'https://example.com/{i}',
                       apply_url=f'https://example.com/{i}',content_hash=str(i),requirements=requirements,
                       description='Python project',published_at=datetime.now(timezone.utc),is_demo=False))
        db.commit()
        jobs=load_cv_jobs(db)
        assert len(jobs)==3
        for item in jobs:
            assert item['description']==('' if item['requirements'] else 'Python project')


def test_transferable_language_and_years_cannot_make_an_unknown_occupation_relevant():
    result=evaluate('Mục tiêu: Lập trình viên Python. Kinh nghiệm: 2 năm phát triển phần mềm. Tiếng Anh, Linux.',[
        job(title='Product Manager IVU',industry='other',skills=[],requirements=['English']),
        job(2,title='Chuyên Viên Chứng Từ',industry='other',skills=[],requirements=['Tiếng Anh.','1 năm kinh nghiệm.']),
        job(3,title='IT-Admin',industry='it',skills=[],requirements=['Linux, English.']),
        job(4,title='Python Developer',industry='it',requirements=['Python, English.']),
        job(5,title='IT-Projektmanager',industry='it',requirements=['Python, English.']),
        job(6,title='Senior Cloud Engineer',industry='it',requirements=['Python, Linux.']),
    ])
    assert [j['id'] for j in result['matched_jobs']]==[4]
    assert evaluate('English', [job(title='Product Manager IVU',industry='other',skills=[],requirements=['English'])])['score'] is None


@pytest.mark.parametrize('value,status,coverage',[(7.5,'matched',1),(6,'partial',.5),(None,'unconfirmed',0)])
def test_language_certificate_thresholds_are_compared_not_just_the_name(value,status,coverage):
    rated=evaluate_job(profile('Python. Tôi có IELTS'+(' '+str(value) if value is not None else '')+'.'),
                       job(requirements=['Python. Bắt buộc IELTS 6.5.']))
    row=next(c for c in rated['criteria'] if c['requirement']=='IELTS')
    assert row['status']==status and row['coverage']==coverage


def test_education_dates_do_not_count_as_work_and_overlapping_jobs_are_not_summed():
    text='Học vấn\n01/2015 - 12/2018\nKinh nghiệm\n01/2020 - 12/2022 Developer\n01/2022 - 12/2023 Developer\nHọc vấn\n01/2010 - 12/2014'
    assert dated_experience(text)==4
    assert dated_experience('Học vấn\n01/2020 - 12/2024') is None


def test_similarity_api_is_bounded_and_never_downloads_a_model_on_bad_input():
    from backend.ai_server import app as ai
    with patch('backend.ai_server.semantic_similarities') as score,ai.test_client() as client:
        assert client.post('/similarities',json={'cv_text':'Python','jobs':[{}]*41}).status_code==400
        score.assert_not_called()
        score.return_value={1:.8}
        r=client.post('/similarities',json={'cv_text':'Python','jobs':[job()]})
        assert r.status_code==200 and r.json['scores']==[{'id':1,'similarity':.8}]


def test_required_qualification_outside_vocabulary_is_not_silently_ignored():
    r=evaluate('IELTS 8.0. Giảng dạy.',[job(title='Teacher',industry='education',requirements=['Giảng dạy. IELTS 7.0.','Bắt buộc tốt nghiệp đại học sư phạm.'])])
    assert r['score']<100
    assert any(c['kind']=='context' and c['status']=='unconfirmed' for c in r['matched_jobs'][0]['criteria'])


def test_protected_job_requirements_are_not_scored():
    a=evaluate('Python',[job(requirements=['Python.'])])
    b=evaluate('Python',[job(requirements=['Python.','Độ tuổi từ 25 đến 35.','Giới tính nam.'])])
    assert a['score']==b['score']


def test_extra_hobby_skill_does_not_redirect_an_explicit_career_goal():
    jobs=[job(title='Web Pentest Intern',industry='cybersecurity',skills=['Web Pentest']),
          job(2,title='Graphic Designer',industry='design',skills=['Photoshop'])]
    r=evaluate('Sinh viên an toàn thông tin. Web Pentest. Kỹ năng khác: Photoshop.',jobs)
    assert [j['id'] for j in r['matched_jobs']]==[1]


def test_accentless_goal_has_the_same_scope_as_accented_vietnamese():
    assert profile('Sinh viên an toàn thông tin. Python Linux.')['target_industry']==profile('Sinh vien an toan thong tin. Python Linux.')['target_industry']=='cybersecurity'
