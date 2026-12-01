from app import app


def test_demo_passwords_no_longer_grant_admin_access(monkeypatch):
    monkeypatch.setenv('ADMIN_API_KEY','testing-private-admin-key-unique')
    with app.test_client() as client:
        for password in ('a6-admin-2026','a6-admin-secret-key-2026','replace-with-a-long-random-secret'):
            assert client.post('/admin/login',json={'username':'admin','password':password}).status_code==401
        assert client.get('/admin').status_code==302
        assert client.post('/admin/login',json={'username':'admin','password':'testing-private-admin-key-unique'}).status_code==200
        assert client.get('/admin').status_code==200


def test_placeholder_configuration_cannot_be_used_to_sign_in(monkeypatch):
    monkeypatch.setenv('ADMIN_API_KEY','replace-with-a-long-random-secret')
    with app.test_client() as client:
        assert client.post('/admin/login',json={'username':'admin','password':'replace-with-a-long-random-secret'}).status_code==503
