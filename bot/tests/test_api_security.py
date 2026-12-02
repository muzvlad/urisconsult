"""Тесты безопасности границ API (спека 069).

Проверяются: whitelist изменяемых полей анкеты, ограничение попыток входа,
отдача только зарегистрированных файлов, валидация multipart и запуск API
через WSGI-сервер.
"""
import asyncio
import io
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import api_server  # noqa: E402
from services import db  # noqa: E402


@pytest.fixture
def api_env(tmp_path, monkeypatch):
    """API с временной БД и временным каталогом документов."""
    db_file = tmp_path / "test_users.db"
    users_dir = tmp_path / "Users"
    users_dir.mkdir(parents=True, exist_ok=True)
    docs_dir = tmp_path / "docs"
    docs_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(db, "DB_PATH", str(db_file))
    monkeypatch.setattr(db, "USERS_DIR", str(users_dir))
    monkeypatch.setattr(api_server, "DOCS_DIR", str(docs_dir))
    # Сессия всегда есть: проверяем сами эндпоинты, а не авторизацию
    monkeypatch.setattr(api_server, "_current_session",
                        lambda: {"role": "admin", "login": "test"})
    asyncio.run(db.init_db())

    client = api_server.app.test_client()
    headers = {}
    if api_server.API_TOKEN:
        headers["X-API-Token"] = api_server.API_TOKEN
    return client, headers, docs_dir


def _create_worker(worker_id="00001", **fields):
    data = {"id": worker_id, "name": "Иванов Иван", "telegram_id": 111,
            "telegram_username": "ivan"}
    data.update(fields)
    asyncio.run(db.save_worker(data))
    return data


class TestUpdateWorkerWhitelist:
    def test_service_fields_are_ignored(self, api_env):
        client, headers, _ = api_env
        _create_worker(telegram_id=111, telegram_username="ivan")

        resp = client.put("/api/workers/00001", json={
            "name": "Петров Пётр",
            "telegram_id": 999,
            "telegram_username": "hacker",
        }, headers=headers)

        assert resp.status_code == 200
        worker = asyncio.run(db.get_worker("00001"))
        assert worker["name"] == "Петров Пётр"
        assert worker["telegram_id"] == 111
        assert worker["telegram_username"] == "ivan"

    def test_personal_fields_are_saved(self, api_env):
        client, headers, _ = api_env
        _create_worker()

        resp = client.put("/api/workers/00001", json={
            "phone_main": "+79001234567",
            "citizenship": "Студент",
        }, headers=headers)

        assert resp.status_code == 200
        worker = asyncio.run(db.get_worker("00001"))
        assert worker["phone_main"] == "+79001234567"
        assert worker["citizenship"] == "Студент"

    def test_partial_update_keeps_other_fields(self, api_env):
        client, headers, _ = api_env
        _create_worker(manager="Петров П.П.")

        client.put("/api/workers/00001", json={"position": "Водитель"}, headers=headers)

        worker = asyncio.run(db.get_worker("00001"))
        assert worker["position"] == "Водитель"
        assert worker["manager"] == "Петров П.П."

    def test_invalid_json_returns_400(self, api_env):
        client, headers, _ = api_env
        _create_worker()

        resp = client.put("/api/workers/00001", data="не json",
                          content_type="application/json", headers=headers)

        assert resp.status_code == 400


class TestLoginRateLimit:
    @pytest.fixture(autouse=True)
    def _clear_attempts(self):
        api_server._login_failures.clear()
        yield
        api_server._login_failures.clear()

    def test_limit_blocks_after_max_attempts(self, api_env, monkeypatch):
        client, headers, _ = api_env
        monkeypatch.setattr(api_server, "ADMIN_LOGIN", "")
        monkeypatch.setattr(api_server, "ADMIN_PASSWORD", "")
        monkeypatch.setattr(api_server.db, "get_ui_user", _no_user)

        for _ in range(api_server.LOGIN_MAX_ATTEMPTS):
            resp = client.post("/api/auth/login",
                               json={"login": "test", "password": "wrong"})
            assert resp.status_code == 401

        resp = client.post("/api/auth/login",
                           json={"login": "test", "password": "wrong"})
        assert resp.status_code == 429
        assert int(resp.headers["Retry-After"]) > 0

    def test_successful_login_resets_counter(self, api_env, monkeypatch):
        client, headers, _ = api_env
        monkeypatch.setattr(api_server, "ADMIN_LOGIN", "admin")
        monkeypatch.setattr(api_server, "ADMIN_PASSWORD", "secret-pass")

        for _ in range(api_server.LOGIN_MAX_ATTEMPTS - 1):
            client.post("/api/auth/login",
                        json={"login": "admin", "password": "wrong"})

        resp = client.post("/api/auth/login",
                           json={"login": "admin", "password": "secret-pass"})
        assert resp.status_code == 200
        assert not api_server._login_failures

    def test_limit_is_per_login_pair(self, api_env, monkeypatch):
        client, headers, _ = api_env
        monkeypatch.setattr(api_server, "ADMIN_LOGIN", "")
        monkeypatch.setattr(api_server, "ADMIN_PASSWORD", "")
        monkeypatch.setattr(api_server.db, "get_ui_user", _no_user)

        for _ in range(api_server.LOGIN_MAX_ATTEMPTS):
            client.post("/api/auth/login",
                        json={"login": "first", "password": "wrong"})

        resp = client.post("/api/auth/login",
                           json={"login": "second", "password": "wrong"})
        assert resp.status_code == 401


async def _no_user(login):
    return None


class TestServeDoc:
    def test_registered_file_is_served(self, api_env):
        client, headers, docs_dir = api_env
        _create_worker()
        worker_dir = docs_dir / "00001"
        worker_dir.mkdir(parents=True, exist_ok=True)
        (worker_dir / "pas.jpg").write_bytes(b"jpeg")
        asyncio.run(db.save_documents("00001", {"passport": "pas.jpg"}))

        resp = client.get("/docs/00001/pas.jpg", headers=headers)

        assert resp.status_code == 200
        assert resp.data == b"jpeg"

    def test_unregistered_file_is_not_served(self, api_env):
        client, headers, docs_dir = api_env
        _create_worker()
        worker_dir = docs_dir / "00001"
        worker_dir.mkdir(parents=True, exist_ok=True)
        (worker_dir / "secret.jpg").write_bytes(b"secret")

        resp = client.get("/docs/00001/secret.jpg", headers=headers)

        assert resp.status_code == 404
        assert b"secret" not in resp.data


class TestUploadDocumentValidation:
    def _png(self):
        # Минимальный валидный PNG (сигнатура + IHDR)
        return (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01"
                b"\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
                b"\x00\x00\x00\nIDATx\x9cc\x00\x01\x00\x00\x05\x00\x01"
                b"\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82")

    def test_unknown_doc_type_is_rejected(self, api_env):
        client, headers, _ = api_env
        _create_worker()

        resp = client.post("/api/workers/00001/documents", headers=headers, data={
            "doc_type": "unknown_type",
            "file": (io.BytesIO(self._png()), "x.png"),
        }, content_type="multipart/form-data")

        assert resp.status_code == 400

    def test_foreign_old_filename_is_rejected(self, api_env):
        client, headers, docs_dir = api_env
        _create_worker()
        _create_worker(worker_id="00002")
        worker_dir = docs_dir / "00001"
        worker_dir.mkdir(parents=True, exist_ok=True)
        (worker_dir / "other.jpg").write_bytes(b"other")
        asyncio.run(db.save_documents("00002", {"passport": "other.jpg"}))

        resp = client.post("/api/workers/00001/documents", headers=headers, data={
            "doc_type": "passport",
            "old_filename": "other.jpg",
            "file": (io.BytesIO(self._png()), "x.png"),
        }, content_type="multipart/form-data")

        assert resp.status_code == 404
        # Файл чужой анкеты не перезаписан
        assert (worker_dir / "other.jpg").read_bytes() == b"other"

    def test_doc_type_mismatch_is_rejected(self, api_env):
        client, headers, docs_dir = api_env
        _create_worker()
        worker_dir = docs_dir / "00001"
        worker_dir.mkdir(parents=True, exist_ok=True)
        (worker_dir / "pas.jpg").write_bytes(b"pas")
        asyncio.run(db.save_documents("00001", {"passport": "pas.jpg"}))

        resp = client.post("/api/workers/00001/documents", headers=headers, data={
            "doc_type": "patent_snils",
            "old_filename": "pas.jpg",
            "file": (io.BytesIO(self._png()), "x.png"),
        }, content_type="multipart/form-data")

        assert resp.status_code == 400
        assert (worker_dir / "pas.jpg").read_bytes() == b"pas"

    def test_unsafe_old_filename_is_rejected(self, api_env):
        client, headers, _ = api_env
        _create_worker()

        resp = client.post("/api/workers/00001/documents", headers=headers, data={
            "doc_type": "passport",
            "old_filename": "../pas.jpg",
            "file": (io.BytesIO(self._png()), "x.png"),
        }, content_type="multipart/form-data")

        assert resp.status_code == 400


class TestServeApi:
    def test_falls_back_to_werkzeug_without_waitress(self, monkeypatch):
        calls = {}

        def fake_make_server(host, port, app, threaded=False):
            calls["args"] = (host, port, threaded)
            return _FakeServer()

        import builtins
        real_import = builtins.__import__

        def fake_import(name, *args, **kwargs):
            if name == "waitress":
                raise ImportError("нет waitress")
            return real_import(name, *args, **kwargs)

        monkeypatch.setattr(builtins, "__import__", fake_import)
        monkeypatch.setattr("werkzeug.serving.make_server", fake_make_server)

        api_server.serve_api(host="127.0.0.1", port=1234)

        assert calls["args"] == ("127.0.0.1", 1234, True)

    def test_uses_waitress_when_available(self, monkeypatch):
        calls = {}

        class FakeWaitress:
            @staticmethod
            def serve(app, host=None, port=None, threads=None):
                calls["args"] = (host, port, threads)

        import sys
        monkeypatch.setitem(sys.modules, "waitress", FakeWaitress)

        api_server.serve_api(host="127.0.0.1", port=1234)

        assert calls["args"] == ("127.0.0.1", 1234, 8)


class _FakeServer:
    def serve_forever(self):
        return None
