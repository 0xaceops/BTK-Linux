"""Admin navigation and moderation must preserve the server-side boundary."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import app, ADMIN_PAGES
from backend.models import Base, Job


@pytest.mark.parametrize('path', [item[0] for item in ADMIN_PAGES.values()])
def test_admin_sections_require_session_before_rendering(path):
    with patch('app.Session', side_effect=AssertionError('No database before login')), app.test_client() as client:
        for state in ({}, {'is_admin': False, 'role': 'user'}):
            with client.session_transaction() as session:
                session.clear(); session.update(state)
            response = client.get(path)
            assert response.status_code == 302 and response.headers['Location'].endswith('/admin/login')
            assert 'no-store' in response.headers['Cache-Control']
        assert client.get(path, headers={'X-Admin-Key': 'not-an-html-session'}).status_code == 302


@pytest.mark.parametrize('section', list(ADMIN_PAGES))
def test_sections_share_navigation_and_only_render_their_own_controls(section):
    with app.test_client() as client:
        with client.session_transaction() as session: session['is_admin'] = True
        response = client.get(ADMIN_PAGES[section][0])
        assert response.status_code == 200 and 'no-store' in response.headers['Cache-Control']
        html = response.text
        assert f'data-admin-page="{section}"' in html
        assert html.count('aria-current="page"') == 1
        for route, _, _ in ADMIN_PAGES.values(): assert f'href="{route}"' in html
        controls = {'sources':'source-form', 'monitoring':'vm-cards', 'moderation':'flagged-jobs-list',
                    'import':'job-import-form', 'logs':'log-filters', 'notifications':'telegram-status'}
        for owner, control in controls.items(): assert (f'id="{control}"' in html) == (section == owner)
        assert ('data-news-admin>' in html) == (section == 'news')
        assert 'cdn.tailwindcss.com' not in html


def test_reverse_proxy_exposes_each_known_admin_section_without_opening_arbitrary_paths():
    import re
    config = (Path(__file__).resolve().parents[1] / 'deploy/public.nginx.conf').read_text()
    pattern = next(line.strip().split()[2] for line in config.splitlines() if 'location ~ ^/admin(' in line)
    for path in [item[0] for item in ADMIN_PAGES.values()]: assert re.fullmatch(pattern, path)
    for path in ['/admin/secrets', '/admin/sources/extra', '/administrator']: assert not re.fullmatch(pattern, path)


@pytest.fixture
def moderation_client():
    engine = create_engine('sqlite://')
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    now = datetime.now(timezone.utc)
    with factory.begin() as db:
        for index in range(55):
            db.add(Job(title=f'Public {index}', company='Example', source='Test', source_url='https://example.com',
                       apply_url='https://example.com', content_hash=f'public-{index}', published_at=now,
                       created_at=now + timedelta(seconds=index)))
        for index in range(23):
            db.add(Job(title=f'Pending {index}', company='Example', source='Test', source_url='https://example.com',
                       apply_url='https://example.com', content_hash=f'pending-{index}', published_at=now,
                       created_at=now - timedelta(seconds=index), is_flagged=True, risk_score=90))
        db.add(Job(title='Previously approved', company='Example', source='Test', source_url='https://example.com',
                   apply_url='https://example.com', content_hash='approved', published_at=now,
                   is_flagged=False, risk_score=90))
        db.add(Job(title='Too old', company='Example', source='Test', source_url='https://example.com',
                   apply_url='https://example.com', content_hash='old', published_at=now-timedelta(days=31), is_flagged=True))
    with patch('app.Session', factory), patch('app.cache', None), app.test_client() as client:
        yield client


def test_moderation_filter_is_private_and_paginates_pending_jobs_before_limit(moderation_client):
    client = moderation_client
    assert client.get('/api/jobs?flagged_only=1').status_code == 401
    with client.session_transaction() as session: session['is_admin'] = True
    first = client.get('/api/jobs?flagged_only=1&limit=20&page=1')
    second = client.get('/api/jobs?include_flagged=1&flagged_only=1&limit=20&page=2')
    assert first.json['total'] == second.json['total'] == 23
    assert len(first.json['jobs']) == 20 and len(second.json['jobs']) == 3
    assert 'no-store' in first.headers['Cache-Control']
    first_ids = {row['id'] for row in first.json['jobs']}
    assert first_ids.isdisjoint({row['id'] for row in second.json['jobs']})
    assert all(row['is_flagged'] and row['title'].startswith('Pending') for row in first.json['jobs'])
    approved_id = first.json['jobs'][0]['id']
    assert client.post('/api/jobs/moderate', json={'id':approved_id, 'action':'approve'}).status_code == 200
    after = client.get('/api/jobs?flagged_only=1').json
    assert after['total'] == 22 and approved_id not in {row['id'] for row in after['jobs']}
    hidden_id = after['jobs'][0]['id']
    assert client.post('/api/jobs/moderate', json={'id':hidden_id, 'action':'ban'}).status_code == 200
    assert client.get('/api/jobs?flagged_only=1').json['total'] == 21
    with client.session_transaction() as session: session.clear()
    assert all(not row['is_flagged'] for row in client.get('/api/jobs').json['jobs'])


def test_moderation_does_not_read_or_write_the_public_job_cache(moderation_client):
    class PublicCache:
        def incr(self, key): return 1
        def expire(self, key, seconds): pass
        def get(self, key): raise AssertionError('Private job data must bypass public cache')
        def setex(self, *args): raise AssertionError('Do not cache private job data')
    with moderation_client.session_transaction() as state: state['is_admin'] = True
    with patch('app.cache', PublicCache()):
        response = moderation_client.get('/api/jobs?flagged_only=1')
    assert response.status_code == 200 and response.json['total'] == 23
    assert 'private, no-store' in response.headers['Cache-Control']
