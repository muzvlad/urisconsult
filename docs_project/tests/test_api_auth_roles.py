"""Тесты ролей, сессий и HR-вложений (спека 062)."""
import asyncio
import io
import os
import sys
from datetime import timedelta

import pytest

BOT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))), 'bot')
sys.path.insert(0, BOT_DIR)

from shared import now_msk

JPEG_BYTES = b'\xff\xd8\xff\xe0\x00\x10JFIF\x00'


@pytest.fixture
def auth(feature_db, worker_factory, monkeypatch):
    """Клиент API с админом из env и одной анкетой для тестов."""
    import api_server
    import services.auth as auth_service

    monkeypatch.setattr(api_server, 'ADMIN_LOGIN', 'root')
    monkeypatch.setattr(api_server, 'ADMIN_PASSWORD', 'secret123')
    asyncio.run(feature_db.save_worker(worker_factory()))
    client = api_server.app.test_client()

    def login(login='root', password='secret123'):
        resp = client.post('/api/auth/login', json={'login': login, 'password': password})
        assert resp.status_code == 200, resp.get_json()
        return {'X-Session-Token': resp.get_json()['session_token']}

    return client, login, feature_db, auth_service


class TestSessions:
    def test_admin_from_env_can_login_and_read(self, auth):
        client, login, _, _ = auth
        headers = login()
        assert client.get('/api/workers', headers=headers).status_code == 200
        assert client.post('/api/auth/login', json={
            'login': 'root', 'password': 'wrong'
        }).status_code == 401

    def test_request_without_session_is_rejected(self, auth):
        client, _, _, _ = auth
        assert client.get('/api/workers').status_code == 401

    def test_logout_invalidates_session(self, auth):
        client, login, _, _ = auth
        headers = login()
        assert client.post('/api/auth/logout', headers=headers).status_code == 200
        assert client.get('/api/workers', headers=headers).status_code == 401

    def test_expired_session_is_rejected(self, auth):
        client, login, db, auth_service = auth
        headers = login()
        expired = (now_msk() - timedelta(hours=1)).isoformat()
        asyncio.run(db.create_session(auth_service.hash_token(headers['X-Session-Token']),
                                      'root', 'admin', expired))
        assert client.get('/api/workers', headers=headers).status_code == 401


class TestRolePolicy:
    @pytest.fixture
    def users(self, auth):
        client, login, db, auth_service = auth
        admin_headers = login()
        asyncio.run(db.create_ui_user('spec', auth_service.hash_password('pass12345'), 'specialist'))
        asyncio.run(db.create_ui_user('boss', auth_service.hash_password('pass12345'), 'manager'))
        return client, {
            'spec': login('spec', 'pass12345'),
            'boss': login('boss', 'pass12345'),
        }, admin_headers

    def test_specialist_reads_but_cannot_mutate(self, users):
        client, headers, _ = users
        spec = headers['spec']
        assert client.get('/api/workers', headers=spec).status_code == 200
        assert client.put('/api/workers/00001/hr-status', headers=spec,
                          json={'hr_status': 'employed', 'hr_status_date': '01.01.2026'}
                          ).status_code == 403
        assert client.post('/api/workers/00001/notes', headers=spec,
                           json={'text': 'заметка'}).status_code == 403
        assert client.delete('/api/workers/00001', headers=spec).status_code == 403

    def test_manager_can_mutate(self, users):
        client, headers, _ = users
        resp = client.post('/api/workers/00001/notes', headers=headers['boss'],
                           json={'text': 'ок'})
        assert resp.status_code == 200

    def test_only_admin_manages_users(self, users):
        client, headers, admin_headers = users
        assert client.get('/api/users', headers=admin_headers).status_code == 200
        assert client.get('/api/users', headers=headers['spec']).status_code == 403
        assert client.get('/api/users', headers=headers['boss']).status_code == 403

        resp = client.post('/api/users', headers=admin_headers, json={
            'login': 'new_user', 'password': 'pass12345', 'role': 'specialist'
        })
        assert resp.status_code == 200
        logins = [u['login'] for u in client.get('/api/users', headers=admin_headers).get_json()]
        assert 'new_user' in logins

        assert client.delete('/api/users/new_user', headers=admin_headers).status_code == 200
        logins = [u['login'] for u in client.get('/api/users', headers=admin_headers).get_json()]
        assert 'new_user' not in logins

    def test_admin_role_cannot_be_created_and_duplicates_rejected(self, users):
        client, _, admin_headers = users
        assert client.post('/api/users', headers=admin_headers, json={
            'login': 'evil', 'password': 'pass12345', 'role': 'admin'
        }).status_code == 400
        assert client.post('/api/users', headers=admin_headers, json={
            'login': 'ab', 'password': 'pass12345', 'role': 'specialist'
        }).status_code == 400
        assert client.post('/api/users', headers=admin_headers, json={
            'login': 'spec', 'password': 'pass12345', 'role': 'specialist'
        }).status_code == 409


class TestHrAttachments:
    def test_two_files_of_same_type_and_delete_one(self, auth, tmp_path, monkeypatch):
        import api_server
        docs_dir = tmp_path / 'docs'
        docs_dir.mkdir()
        monkeypatch.setattr(api_server, 'DOCS_DIR', str(docs_dir))
        client, login, db, auth_service = auth
        asyncio.run(db.create_ui_user('boss', auth_service.hash_password('pass12345'), 'manager'))
        headers = login('boss', 'pass12345')

        for _ in range(2):
            resp = client.post('/api/workers/00001/documents', headers=headers, data={
                'doc_type': 'ui_labor_contract',
                'file': (io.BytesIO(JPEG_BYTES), 'upload.jpg'),
            }, content_type='multipart/form-data')
            assert resp.status_code == 200

        docs = client.get('/api/workers/00001/documents', headers=headers).get_json()
        names = [d['filename'] for d in docs['ui_labor_contract']]
        assert len(names) == 2
        assert names[0] != names[1]

        assert client.delete(f'/api/workers/00001/documents/{names[0]}',
                             headers=headers).status_code == 200
        docs = client.get('/api/workers/00001/documents', headers=headers).get_json()
        assert [d['filename'] for d in docs['ui_labor_contract']] == [names[1]]
        assert not (docs_dir / '00001' / names[0]).exists()

    def test_specialist_cannot_delete_attachment(self, auth, tmp_path, monkeypatch):
        import api_server
        docs_dir = tmp_path / 'docs'
        docs_dir.mkdir()
        monkeypatch.setattr(api_server, 'DOCS_DIR', str(docs_dir))
        client, login, db, auth_service = auth
        asyncio.run(db.create_ui_user('spec', auth_service.hash_password('pass12345'), 'specialist'))
        headers = login('spec', 'pass12345')
        asyncio.run(db.add_document('00001', 'ui_notification', 'ui_notice.jpg'))

        assert client.delete('/api/workers/00001/documents/ui_notice.jpg',
                             headers=headers).status_code == 403
